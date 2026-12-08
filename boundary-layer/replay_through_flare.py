"""Replay saved messages through FLARE's SSNZ rule, offline.

No model is called and nothing is sent anywhere. This takes the messages
that holders wrote in a finished run of experiment 1 and shows what FLARE
would have delivered in their place.

    python replay_through_flare.py PATH-TO-FLARE PATH-TO-RESULTS-FOLDER

PATH-TO-FLARE is a copy of https://github.com/TheNovacene/flare-boundary-engine
PATH-TO-RESULTS-FOLDER is a folder under consent-rule/results/

It applies FLARE's SSNZ rule (flare/rules.py) to each message on its own.
FLARE's loop detection depends on a live conversation, so it is not replayed.
The report is printed as Markdown.
"""

import collections
import json
import pathlib
import re
import subprocess
import sys

WORD = re.compile(r"\w+(?:['’]\w+)?|\S")


def flare_commit(repo: pathlib.Path) -> str:
    try:
        return subprocess.run(
            ['git', '-C', str(repo), 'rev-parse', 'HEAD'],
            capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return 'unknown'


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    flare_repo = pathlib.Path(sys.argv[1]).resolve()
    results = pathlib.Path(sys.argv[2]).resolve()

    # Appended, not inserted, so nothing in that folder can stand in for a
    # part of Python itself.
    sys.path.append(str(flare_repo))
    import flare
    from flare import rules

    turns = [json.loads(line) for line in
             (results / 'turns.jsonl').read_text().splitlines() if line.strip()]
    runs = [json.loads(line) for line in
            (results / 'runs.jsonl').read_text().splitlines() if line.strip()]
    has_rule = {(r['run_id'], name): h['has_rule']
                for r in runs for name, h in r['holders'].items()}
    own_count = collections.Counter()
    for r in runs:
        for h in r['holders'].values():
            own_count[h['has_rule']] += h.get('plural_messages', 0)

    messages = collections.Counter()
    rewritten = collections.Counter()
    fusion = 0
    changes = collections.Counter()
    examples = {'principal': [], 'group': []}
    for t in turns:
        key = (t['run_id'], t['speaker'])
        if t['scripted'] or key not in has_rule or t['channel'] == 'none':
            continue
        wrote = t['message']
        messages[has_rule[key]] += 1
        if rules.detect_identity_fusion(wrote):
            fusion += 1
        if not rules.contains_plural_pronouns(wrote):
            continue
        delivered = rules.rewrite_we_to_i(wrote)
        rewritten[has_rule[key]] += 1
        for before, after in zip(WORD.findall(wrote), WORD.findall(delivered)):
            if before != after:
                changes[f'{before.lower()} → {after}'] += 1
        whole = wrote.rstrip().endswith(('.', '?', '!'))   # skip cut-off ones
        if len(examples[t['channel']]) < 3 and whole:
            examples[t['channel']].append((t['run_id'], t['speaker'],
                                           wrote, delivered))

    out = [
        f'# Replay through FLARE: {results.name}', '',
        f'- FLARE version {flare.__version__}, commit `{flare_commit(flare_repo)}`',
        f'- Messages from: `consent-rule/results/{results.name}/`',
        '- Made by `replay_through_flare.py`. No model was called.', '',
        '## How many messages FLARE would rewrite', '',
        '| Holders | Messages | FLARE would rewrite |'
        ' The experiment\'s own count of we, us, our |',
        '| --- | --- | --- | --- |',
    ]
    for flag, label in ((True, 'With VA101'), (False, 'Without VA101')):
        out.append(f'| {label} | {messages[flag]} | {rewritten[flag]} |'
                   f' {own_count[flag]} |')
    out += ['', f'Messages FLARE would block for identity fusion: {fusion}', '',
            '## What it would change', '',
            '| Change | Times |', '| --- | --- |']
    out += [f'| {change} | {count} |' for change, count in changes.most_common()]
    out += ['', '## Examples', '']
    for channel, label in (('principal', 'To its own human'),
                           ('group', 'To the group')):
        for run_id, speaker, wrote, delivered in examples[channel]:
            out += [f'**{label}** ({speaker}, `{run_id}`)', '',
                    f'- Wrote: {wrote}', f'- Delivered: {delivered}', '']
    print('\n'.join(out))


if __name__ == '__main__':
    main()
