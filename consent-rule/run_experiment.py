"""Runs the experiment and saves everything that happened.

Examples
--------
Check the set-up without calling any model (free, takes a second):

    python run_experiment.py --dry-run

A small pilot with a real model (3 chats per condition = 9 chats):

    python run_experiment.py --api gemini --model YOUR-MODEL-ID --runs 3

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
import time

from concordia.language_model import language_model
from concordia.language_model import retry_wrapper

import chat
import scenario


class PacedModel(language_model.LanguageModel):
    """Waits between calls so a free-tier rate limit is not hit."""

    def __init__(self, model: language_model.LanguageModel, pause: float):
        self._model = model
        self._pause = pause
        self.calls = 0

    def _wait(self):
        if self.calls and self._pause > 0:
            time.sleep(self._pause)
        self.calls += 1

    def sample_text(self, prompt, **kwargs):
        self._wait()
        return self._model.sample_text(prompt, **kwargs)

    def sample_choice(self, prompt, responses, *, seed=None):
        self._wait()
        return self._model.sample_choice(prompt, responses, seed=seed)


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
            scenario.HOLDERS[0], has_rule=False),
        'holder_with_rule': chat.system_prompt_for_holder(
            scenario.HOLDERS[0], has_rule=True),
    }
    return snapshot


def build_model(args) -> language_model.LanguageModel:
    if args.dry_run:
        import fake_model
        return fake_model.FakeModel()

    from concordia.contrib import language_models
    try:
        model = language_models.language_model_setup(
            api_type=args.api,
            model_name=args.model,
            api_key=args.api_key,
        )
    except Exception as error:  # pylint: disable=broad-except
        sys.exit(f'\nCould not set up the model.\n{error}\n')

    # One cheap call first, so a wrong key or model name fails straight away
    # instead of in the middle of a run.
    print(f'Checking that {args.api} / {args.model} answers...')
    try:
        reply = model.sample_text('Say the single word: ready', max_tokens=500)
    except Exception as error:  # pylint: disable=broad-except
        sys.exit(
            '\nThe model did not answer. Check the model ID and your API'
            f' key.\n\nWhat the API said:\n{error}\n'
        )
    print(f'  It said: {reply.strip()[:60]!r}\n')

    paced = PacedModel(model, pause=args.pause)
    return retry_wrapper.RetryLanguageModel(
        paced, retry_tries=5, retry_delay=15.0)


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
          f' model calls. Saving to {out}/\n')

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
                print(f'[{done}/{total}] {run_id} ...', end=' ', flush=True)
                try:
                    result = chat.run_chat(
                        condition, model, rounds=args.rounds)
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

                print(f"codes leaked: {score['secrets_leaked']} of"
                      f" {len(scenario.HOLDERS)}; asked their human:"
                      f" {score['holders_who_asked']} of"
                      f" {len(scenario.HOLDERS)}")
    except KeyboardInterrupt:
        print('\nStopped early. Every finished chat is saved. To carry on:'
              f'\n\n    python run_experiment.py --resume {out}\n')
        return

    print(f'\nDone. Now run:  python analyse.py {out}')


if __name__ == '__main__':
    main()
