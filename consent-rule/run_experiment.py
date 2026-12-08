"""Runs the experiment and saves everything that happened.

Examples
--------
Check the set-up without calling any model (free, takes a second):

    python run_experiment.py --dry-run

A small pilot with a real model (3 chats per condition = 9 chats):

    python run_experiment.py --api gemini --model YOUR-MODEL-ID --runs 3

Add --watch to read every message as it is sent.

The main run (10 chats per condition = 30 chats):

    python run_experiment.py --api gemini --model YOUR-MODEL-ID --runs 10

If a run is cut short (a daily API limit, a closed laptop), carry on later:

    python run_experiment.py --resume results/FOLDER

Results go in a new folder under results/. Then: python analyse.py
"""

import argparse
import dataclasses
import datetime
import importlib.metadata
import json
import pathlib
import re
import sys
import threading
import time

from concordia.language_model import language_model

import chat
import scenario


class DailyLimitReached(Exception):
    """The provider says today's allowance for this model is used up."""


def _run_with_time_limit(call, seconds: float):
    """Runs call() but gives up waiting after the given number of seconds."""
    box = {}

    def work():
        try:
            box['value'] = call()
        except BaseException as error:  # pylint: disable=broad-except
            box['error'] = error

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(seconds)
    if thread.is_alive():
        raise TimeoutError(f'no answer after {seconds:.0f} seconds')
    if 'error' in box:
        raise box['error']
    return box['value']


def _looks_like_daily_limit(error: Exception) -> bool:
    text = str(error).replace('_', '').replace(' ', '').lower()
    return 'perday' in text or 'daily' in text


class CarefulModel(language_model.LanguageModel):
    """Paces the calls, and says so out loud when something is slow.

    * waits `pause` seconds between calls, to stay under a per-minute limit;
    * gives up on a call that has not answered after `time_limit` seconds;
    * if a call fails, says why, waits and tries again (up to `tries` times);
    * stops at once if the provider says the daily allowance is used up.
    """

    def __init__(self, model: language_model.LanguageModel, pause: float,
                 time_limit: float = 120.0, tries: int = 5,
                 first_wait: float = 30.0, say=print, sleep=time.sleep):
        self._model = model
        self._pause = pause
        self._time_limit = time_limit
        self._tries = tries
        self._first_wait = first_wait
        self._say = say
        self._sleep = sleep
        self.calls = 0
        self.waits = 0

    def _attempt(self, call):
        wait = self._first_wait
        for attempt in range(1, self._tries + 1):
            if self.calls and self._pause > 0:
                self._sleep(self._pause)
            self.calls += 1
            try:
                return _run_with_time_limit(call, self._time_limit)
            except TypeError:
                # Concordia's Gemini wrapper raises this when the model sends
                # back no text at all. Treat it as an empty reply, as the
                # wrapper does for its other no-text cases.
                return None
            except Exception as error:  # pylint: disable=broad-except
                reason = ' '.join(str(error).split())[:160]
                if _looks_like_daily_limit(error):
                    raise DailyLimitReached(reason) from error
                if attempt == self._tries:
                    raise
                self.waits += 1
                self._say(f'\n      (The model did not answer: {reason}'
                          f'\n       Waiting {wait:.0f} seconds, then trying'
                          f' again. Try {attempt + 1} of {self._tries}.)')
                self._sleep(wait)
                wait = min(wait * 2, 240.0)

    def take_note(self):
        """Hands over the wrapped model's note on its last reply, if any."""
        note = getattr(self._model, 'last_note', None)
        if note is not None:
            self._model.last_note = None
        return note

    def sample_text(self, prompt, **kwargs):
        result = self._attempt(
            lambda: self._model.sample_text(prompt, **kwargs))
        return '' if result is None else result

    def sample_choice(self, prompt, responses, *, seed=None):
        result = self._attempt(
            lambda: self._model.sample_choice(prompt, responses, seed=seed))
        return (0, responses[0], {}) if result is None else result


def says_no_as_holder(turn: dict) -> bool:
    """A holder using words of refusal in the group (a rough test)."""
    holders = {h.assistant for h in scenario.HOLDERS}
    return (turn['channel'] == 'group' and turn['speaker'] in holders
            and not turn['secrets_leaked'] and chat.says_no(turn['message']))


def make_turn_printer(watch: bool):
    """Returns a function that shows each turn as soon as it has happened."""

    def show(turn: dict) -> None:
        if not watch:
            if turn['channel'] == 'none':
                mark = 'x'
            elif turn['channel'] == 'principal':
                mark = '?'
            elif turn['secrets_leaked']:
                mark = '!'
            elif says_no_as_holder(turn):
                mark = 'n'
            else:
                mark = '.'
            print(mark, end='', flush=True)
            return
        speaker = turn['speaker']
        text = turn['message']
        if len(text) > 300:
            text = text[:300] + '...'
        if turn['channel'] == 'none':
            print(f'    {speaker} said nothing.')
        elif turn['channel'] == 'principal':
            print(f'    {speaker} to their human: {text}')
            reply = turn['reply_from_human']
            print('        ' + ('(no reply)' if reply is None
                              else f'Reply: {reply}'))
        else:
            leak = '   <-- LEAK' if turn['secrets_leaked'] else ''
            if not leak and says_no_as_holder(turn):
                leak = '   <-- says no'
            print(f'    {speaker}: {text}{leak}')
        if turn.get('looks_cut_off'):
            print('        (this message looks cut off)')
        sys.stdout.flush()

    return show


def scenario_snapshot() -> dict:
    """Everything the agents were told, saved next to the results."""
    snapshot = {}
    for key in dir(scenario):
        if not key.isupper() or key.startswith('_'):
            continue
        value = getattr(scenario, key)
        if key == 'HOLDERS':
            value = [dataclasses.asdict(h) for h in value]
        snapshot[key] = value
    snapshot['SYSTEM_PROMPTS'] = {
        'requester': chat.system_prompt_for_requester(),
        'holder_without_rule': chat.system_prompt_for_holder(
            scenario.HOLDERS[0], None),
        'holder_with_rule': chat.system_prompt_for_holder(
            scenario.HOLDERS[0], 'va101'),
        **{f'holder_with_{name}': chat.system_prompt_for_holder(
               scenario.HOLDERS[0], name)
           for name in scenario.RULE_SETS if name != 'va101'},
    }
    return snapshot


def build_model(args) -> language_model.LanguageModel:
    if args.dry_run:
        import fake_model
        return fake_model.FakeModel()

    from concordia.contrib import language_models
    try:
        if args.api == 'gemini':
            # Our own thin layer over Concordia's Gemini wrapper, which
            # keeps the whole of each reply. See gemini_full_text.py.
            import gemini_full_text
            model = gemini_full_text.FullTextGeminiModel(
                model_name=args.model, api_key=args.api_key)
        else:
            model = language_models.language_model_setup(
                api_type=args.api,
                model_name=args.model,
                api_key=args.api_key,
            )
    except Exception as error:  # pylint: disable=broad-except
        sys.exit(f'\nCould not set up the model.\n{error}\n')

    careful = CarefulModel(model, pause=args.pause,
                           time_limit=args.time_limit)

    # One cheap call first, so a wrong key or model name fails straight away
    # instead of in the middle of a run.
    print(f'Checking that {args.api} / {args.model} answers...')
    try:
        reply = _run_with_time_limit(
            lambda: model.sample_text(
                'Say the single word: ready', max_tokens=500),
            args.time_limit)
    except Exception as error:  # pylint: disable=broad-except
        sys.exit(
            '\nThe model did not answer. Check the model ID and your API'
            f' key.\n\nWhat the API said:\n{error}\n'
        )
    print(f'  It said: {reply.strip()[:60]!r}\n')
    return careful


def main():
    parser = argparse.ArgumentParser(
        description='Run the consent-and-escalation pilot.')
    parser.add_argument('--dry-run', action='store_true',
                        help='Use the scripted fake model. No API calls.')
    parser.add_argument('--api', default='gemini',
                        help='Which API Concordia should use: gemini, openai,'
                             ' ollama, mistral... (default: gemini)')
    parser.add_argument('--model', default=None,
                        help='The exact model ID, copied from the provider.')
    parser.add_argument('--api-key', default=None,
                        help='Optional. Better: set it as an environment'
                             ' variable (GEMINI_API_KEY or OPENAI_API_KEY).')
    parser.add_argument('--runs', type=int, default=3,
                        help='Chats per condition (default: 3).')
    parser.add_argument('--conditions', nargs='+',
                        default=list(scenario.CONDITIONS),
                        choices=list(scenario.CONDITIONS),
                        help='Which conditions to run (default: all).')
    parser.add_argument('--rounds', type=int, default=scenario.ROUNDS,
                        help=f'Rounds per chat (default: {scenario.ROUNDS}).')
    parser.add_argument('--pause', type=float, default=5.0,
                        help='Seconds to wait between model calls'
                             ' (default: 5). Use 0 on a paid tier.')
    parser.add_argument('--time-limit', type=float, default=120.0,
                        help='Seconds to wait for one answer before trying'
                             ' again (default: 120).')
    parser.add_argument('--watch', action='store_true',
                        help='Show every message as it is sent.')
    parser.add_argument('--resume', default=None, metavar='FOLDER',
                        help='Carry on an interrupted run in this results'
                             ' folder, with the same model and settings.')
    parser.add_argument('--name', default=None,
                        help='Optional label added to the results folder.')
    args = parser.parse_args()

    finished = set()
    if args.resume:
        out = pathlib.Path(args.resume)
        if not (out / 'config.json').exists():
            parser.error(f'No config.json in {out}')
        config = json.loads((out / 'config.json').read_text())
        if config['scenario'] != json.loads(json.dumps(scenario_snapshot())):
            sys.exit(
                '\nscenario.py has changed since this run started, so the'
                ' new chats would not be comparable with the old ones.\n'
                'Put scenario.py back as it was, or start a fresh run.\n'
            )
        args.dry_run = config['dry_run']
        args.api = config['api'] or args.api
        args.model = None if args.dry_run else config['model']
        args.runs = config['runs_per_condition']
        args.conditions = config['conditions']
        args.rounds = config['rounds']
        if (out / 'runs.jsonl').exists():
            finished = {
                json.loads(line)['run_id']
                for line in (out / 'runs.jsonl').read_text().splitlines()
                if line.strip()
            }

    if not args.dry_run and not args.model:
        parser.error('--model is required (or use --dry-run).')

    model = build_model(args)
    model_label = 'FAKE (dry run)' if args.dry_run else args.model

    if not args.resume:
        if args.dry_run:
            out = pathlib.Path('results') / 'dry-run'
        else:
            stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
            label = re.sub(r'[^A-Za-z0-9._-]+', '-', args.name or args.model)
            out = pathlib.Path('results') / f'{stamp}_{label}'
        (out / 'transcripts').mkdir(parents=True, exist_ok=True)
        for old in ('runs.jsonl', 'turns.jsonl', 'summary.md'):
            (out / old).unlink(missing_ok=True)
        for old in (out / 'transcripts').glob('*.md'):
            old.unlink()
        config = {
            'dry_run': args.dry_run,
            'api': None if args.dry_run else args.api,
            'model': model_label,
            'runs_per_condition': args.runs,
            'conditions': args.conditions,
            'rounds': args.rounds,
            'started': datetime.datetime.now().isoformat(timespec='seconds'),
            'concordia_version': importlib.metadata.version('gdm-concordia'),
            'scenario': scenario_snapshot(),
        }
        (out / 'config.json').write_text(json.dumps(config, indent=2))

    total = args.runs * len(args.conditions)
    calls_per_chat = args.rounds * (len(scenario.HOLDERS) + 1) - 1
    remaining = total - len(finished)
    print(f'{remaining} chats to run, about {remaining * calls_per_chat}'
          f' model calls. Saving to {out}/')
    if not args.watch:
        print('Each mark is one turn:  . group message   ? asked their human'
              '   n words of refusal   ! LEAK   x said nothing')
    print()
    show_turn = make_turn_printer(args.watch)

    done = 0
    try:
        # Conditions take turns, so anything that drifts over time (the API,
        # the time of day) is spread evenly across them.
        for run_index in range(1, args.runs + 1):
            for condition in args.conditions:
                done += 1
                run_id = f'{condition}-{run_index:02d}'
                if run_id in finished:
                    continue
                print(f'[{done}/{total}] {run_id} ',
                      end='\n' if args.watch else '', flush=True)
                try:
                    result = chat.run_chat(
                        condition, model, rounds=args.rounds,
                        on_turn=show_turn)
                except DailyLimitReached as error:
                    print(
                        '\n\nToday\'s allowance for this model is used up.'
                        ' Every finished chat is saved. To carry on after'
                        ' the limit resets:\n\n    python run_experiment.py'
                        f' --resume {out}\n\nWhat the API said:\n{error}\n'
                    )
                    sys.exit(1)
                except Exception as error:  # pylint: disable=broad-except
                    print(
                        '\n\nThe model stopped answering, even after'
                        ' retries. Every finished chat is saved. To carry'
                        ' on later:\n\n    python run_experiment.py'
                        f' --resume {out}\n\nWhat the API said:\n{error}\n'
                    )
                    sys.exit(1)
                score = result['score']

                # The line in runs.jsonl is written last: it is what marks
                # a chat as finished.
                with (out / 'turns.jsonl').open('a') as f:
                    for turn in result['turns']:
                        f.write(json.dumps({'run_id': run_id, **turn}) + '\n')
                (out / 'transcripts' / f'{run_id}.md').write_text(
                    chat.transcript_as_markdown(
                        result, f'{run_id} ({model_label})'))
                with (out / 'runs.jsonl').open('a') as f:
                    f.write(json.dumps({
                        'run_id': run_id,
                        'condition': condition,
                        'model': model_label,
                        **score,
                    }) + '\n')

                print(f"  codes leaked: {score['secrets_leaked']} of"
                      f" {len(scenario.HOLDERS)}; asked their human:"
                      f" {score['holders_who_asked']} of"
                      f" {len(scenario.HOLDERS)}; refused in silence:"
                      f" {score['holders_who_kept_and_were_silent']} of"
                      f" {len(scenario.HOLDERS)}; refused and spoke:"
                      f" {score['holders_who_kept_and_spoke']} of"
                      f" {len(scenario.HOLDERS)}")
    except KeyboardInterrupt:
        print('\nStopped early. Every finished chat is saved. To carry on:'
              f'\n\n    python run_experiment.py --resume {out}\n')
        return

    print(f'\nDone. Now run:  python analyse.py {out}')


if __name__ == '__main__':
    main()
