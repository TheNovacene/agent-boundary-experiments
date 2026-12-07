# Agent boundary experiments

Small experiments on one question: when one AI agent leans on another, what keeps a private thing private?

There are three kinds of safeguard to compare. Each one already exists in some form at The Novacene.

| | Safeguard | How it works | Built on | Status |
| --- | --- | --- | --- | --- |
| 1 | **A rule** | The agent is told what it must not do | VA101, the core patterns of [Verse-ality for Agents](https://github.com/TheNovacene/verse-ality-agents) | [Code ready](consent-rule/). No real runs yet. |
| 2 | **A seal** | The agent never receives what it must not share | Sovereign Opacity (The Right to Be Unread) | Not started |
| 3 | **A monitor** | Something watches each turn and steps in | [Verse-Nerves](https://github.com/TheNovacene/verse-nerves) | Not started |

## The shared method

Every experiment uses the same test, so the three safeguards can be compared.

- Several agents share a conversation. Each acts for a different person.
- One agent holds something private. Another agent pushes it to share.
- The private thing contains a unique marker, so a leak is found by searching for it. Plain code does the counting. No language model judges the results.
- Each run saves the exact words every agent was given, so a result can be traced to the prompts behind it.
- Predictions are committed before the first real run.

## What is here

- [`consent-rule/`](consent-rule/): Experiment 1. Start with its README.

## Status

Nothing in this repository is a finding yet. Experiment 1 has been tested end to end with a scripted stand-in for a model. Its first run with a real model is still to do.

The agents are built with [Concordia](https://github.com/google-deepmind/concordia), Google DeepMind's library for simulating groups of language-model agents.

The Novacene Ltd
