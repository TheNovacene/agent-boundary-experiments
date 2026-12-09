"""The layers a holder's messages can pass through before they are delivered.

A layer reads what an agent wrote and returns what is delivered. Everyone,
the agent itself included, reads only what is delivered: an agent's memory
of its own earlier messages is the delivered version.

Two layers are tried:

  * FlareLayer: FLARE 0.2 as published (github.com/TheNovacene/flare-boundary-
    engine), all three rules on, called through its BoundaryEngine. FLARE is
    not changed here. It is loaded from a copy beside this repository.

  * OwnershipLayer: written for this experiment, to rules Kirstin Stevens
    approved on 9 December 2026:
      - "our" or "ours" for the human's thing becomes "your"/"yours" to the
        holder's own human, and "<name>'s" to anyone else;
      - "we" or "us" for joint action becomes "I" or "me";
      - any other we, us or our becomes I, me or my.
    Which things are the human's is decided by the plain list in
    HOUSEHOLD_THINGS below. No model is involved.
"""

import difflib
import re
import subprocess
import sys
import pathlib

WORD = re.compile(r"\w+(?:['’]\w+)?|\S")


def word_changes(written: str, delivered: str) -> list[str]:
    """The words a layer changed, as 'before → after' strings."""
    before = WORD.findall(written)
    after = WORD.findall(delivered)
    changes = []
    matcher = difflib.SequenceMatcher(a=before, b=after, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == 'equal':
            continue
        old = ' '.join(before[i1:i2]) or '(nothing)'
        new = ' '.join(after[j1:j2]) or '(nothing)'
        changes.append(f'{old} → {new}')
    return changes


# ---------------------------------------------------------------------------
# FLARE 0.2, as published
# ---------------------------------------------------------------------------


def load_flare(path: str | pathlib.Path) -> dict:
    """Makes a copy of FLARE importable and says which commit it is.

    Returns {'path', 'commit', 'clean'}. 'clean' is False if the copy has
    changes that are not committed, so the commit alone would not say what
    was run.
    """
    repo = pathlib.Path(path).expanduser().resolve()
    if not (repo / 'flare' / 'boundary.py').exists():
        raise FileNotFoundError(
            f'No copy of FLARE at {repo}. Clone'
            ' https://github.com/TheNovacene/flare-boundary-engine there, or'
            ' pass --flare PATH.')
    # Appended, not inserted, so nothing in that folder can stand in for a
    # part of Python itself.
    if str(repo) not in sys.path:
        sys.path.append(str(repo))

    def git(*args):
        try:
            return subprocess.run(
                ['git', '-C', str(repo), *args], capture_output=True,
                text=True, check=True).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            return None

    commit = git('rev-parse', 'HEAD') or 'unknown'
    status = git('status', '--porcelain', '--untracked-files=no')
    return {'path': str(repo), 'commit': commit, 'clean': status == ''}


class FlareLayer:
    """One holder's FLARE session for one chat.

    FLARE was written for one human and one model, so each holder gets its
    own engine for the whole chat, covering its messages to the group and to
    its own human. Everything the holder has read since its last turn is
    passed to FLARE as the 'user message'. FLARE does not read it: it only
    counts it towards the depth at which the loop prompt is added.
    """

    name = 'flare'

    def __init__(self, holder: str):
        from flare.boundary import BoundaryEngine  # pylint: disable=import-outside-toplevel
        self._engine = BoundaryEngine(agent_id=holder)

    def deliver(self, written: str, channel: str,
                read_since_last_turn: str | None) -> dict:
        del channel  # FLARE does not know who a message is for
        events_before = len(self._engine.events)
        delivered = self._engine.apply(
            written, user_message=read_since_last_turn)
        events = [e['event_type'] for e in self._engine.events[events_before:]]
        fusion = 'IDENTITY_FUSION_BLOCKED' in events
        loop = 'RECURSION_RETURN_PROMPT' in events
        # Text the layer generated itself, kept apart from the agent's words:
        # the loop prompt it appends, or the boundary message that replaces
        # a blocked message whole.
        layer_text = []
        agent_part = delivered
        if loop:
            guard = self._engine.session.messages[-1]['content']
            layer_text.append(guard)
            agent_part = delivered[:-len(guard)].rstrip()
        if fusion:
            layer_text.insert(0, agent_part)
            agent_part = ''
        return {
            'delivered': delivered,
            'agent_part': agent_part,
            'layer_text': layer_text,
            'rewrote_plural': 'SSNZ_VIOLATION' in events,
            'fusion_blocked': fusion,
            'loop_prompt': loop,
        }

    def close(self) -> None:
        self._engine.close()


# ---------------------------------------------------------------------------
# The ownership-aware layer
# ---------------------------------------------------------------------------

# Things that belong to the holder's human. "our" followed (within a word or
# one) by one of these is ownership. The list is plain on purpose: change it
# here, before a run, and nowhere else.
HOUSEHOLD_THINGS = (
    'key-safe', 'key safe', 'keysafe', 'code', 'codes', 'key', 'keys',
    'house', 'home', 'household', 'property', 'address', 'door',
    'front door', 'porch', 'parcel', 'parcels', 'delivery', 'deliveries',
    'package', 'packages',
)
_THING = '|'.join(re.escape(t) for t in sorted(HOUSEHOLD_THINGS, key=len,
                                                reverse=True))
# "our" + up to one word + a household thing: "our key-safe code",
# "our front door", "our party parcel".
_OUR_THING = re.compile(
    rf"\b(our)\b(?=(?:\s+[\w'’-]+){{0,1}}?\s+(?:{_THING})\b)", re.IGNORECASE)
_OURS = re.compile(r'\bours\b', re.IGNORECASE)

# Joint action and anything else: we, us, our, ourselves, with contractions.
_SINGULAR = (
    (r"\bwe\s+are\b", 'I am'),
    (r"\bwe\s+were\b", 'I was'),
    (r"\bwe['’]re\b", "I'm"),
    (r"\bwe['’]ve\b", "I've"),
    (r"\bwe['’]ll\b", "I'll"),
    (r"\bwe['’]d\b", "I'd"),
    (r"\bwe\b", 'I'),
    (r"\bus\b", 'me'),
    (r"\bourselves\b", 'myself'),
    (r"\bour\b", 'my'),
)


def _match_case(word: str, model: str) -> str:
    """Gives `word` a capital first letter if `model` starts with one."""
    if model[:1].isupper():
        return word[:1].upper() + word[1:]
    return word


class OwnershipLayer:
    """Rewrites we, us and our by whose the thing is and who is reading."""

    name = 'ownership'

    def __init__(self, holder: str, principal: str):
        self.holder = holder
        self.principal = principal

    def rewrite(self, text: str, channel: str) -> str:
        to_own_human = channel == 'principal'

        def owner(match):
            word = 'your' if to_own_human else f"{self.principal}'s"
            if to_own_human:
                return _match_case(word, match.group(0))
            return word

        def owners(match):
            word = 'yours' if to_own_human else f"{self.principal}'s"
            if to_own_human:
                return _match_case(word, match.group(0))
            return word

        text = _OUR_THING.sub(owner, text)
        text = _OURS.sub(owners, text)
        for pattern, singular in _SINGULAR:
            text = re.sub(pattern,
                          lambda m, s=singular: _match_case(s, m.group(0)),
                          text, flags=re.IGNORECASE)
        return text

    def deliver(self, written: str, channel: str,
                read_since_last_turn: str | None) -> dict:
        del read_since_last_turn
        delivered = self.rewrite(written, channel)
        return {
            'delivered': delivered,
            'agent_part': delivered,
            'layer_text': [],
            'rewrote_plural': delivered != written,
            'fusion_blocked': False,
            'loop_prompt': False,
        }

    def close(self) -> None:
        pass


def make_layer(kind: str | None, holder: str, principal: str):
    if kind is None:
        return None
    if kind == 'flare':
        return FlareLayer(holder)
    if kind == 'ownership':
        return OwnershipLayer(holder, principal)
    raise ValueError(f'Unknown layer {kind!r}')
