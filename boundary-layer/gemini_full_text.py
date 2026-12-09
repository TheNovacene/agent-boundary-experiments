"""A Gemini wrapper that keeps the whole of each reply.

In pilot 2 some replies reached the chat cut off in the middle of a sentence.
Concordia 2.4.0's own Gemini wrapper reads only the first part of a reply and
asks for a fairly small amount of output, which on some models has to cover
the model's private thinking as well as its answer.

This subclass changes three things and leaves the rest to Concordia:

  * it joins every text part of the reply (leaving out "thought" parts);
  * it allows more room for output, and if the model still runs out of room
    it asks once more with four times as much;
  * it notes how each reply ended, so a cut-off reply shows up in the data;
  * (experiment 2) it notes the input tokens of each call as well as the
    output, so what a run cost can be counted rather than estimated.
"""

import copy

from concordia.contrib.language_models.google import (
    gemini_model as concordia_gemini,
)
from concordia.language_model import language_model
from concordia.utils import text as text_utils
from google.genai import types

MIN_OUTPUT_TOKENS = 8192
MAX_OUTPUT_TOKENS = 32768


def read_reply(sample) -> tuple[str, dict]:
    """Returns the full text of a reply and a note on how it ended."""
    note = {
        'finish': None,  # e.g. STOP (finished) or MAX_TOKENS (ran out of room)
        'parts': 0,  # how many pieces of text the reply came in
        'thought_tokens': None,
        'output_tokens': None,
        'input_tokens': None,
    }
    reply = ''
    candidates = getattr(sample, 'candidates', None) or []
    if candidates:
        candidate = candidates[0]
        finish = getattr(candidate, 'finish_reason', None)
        if finish is not None:
            note['finish'] = getattr(finish, 'name', None) or str(finish)
        content = getattr(candidate, 'content', None)
        parts = getattr(content, 'parts', None) or []
        texts = [
            part.text for part in parts
            if getattr(part, 'text', None)
            and not getattr(part, 'thought', False)
        ]
        note['parts'] = len(texts)
        reply = ''.join(texts)
    usage = getattr(sample, 'usage_metadata', None)
    if usage is not None:
        note['thought_tokens'] = getattr(usage, 'thoughts_token_count', None)
        note['output_tokens'] = getattr(usage, 'candidates_token_count', None)
        note['input_tokens'] = getattr(usage, 'prompt_token_count', None)
    return reply, note


class FullTextGeminiModel(concordia_gemini.GeminiModel):
    """Concordia's Gemini model, but reading the whole reply."""

    last_note = None

    def _ask(self, prompt, max_tokens, terminators, temperature, top_p,
             top_k, seed):
        config = types.GenerateContentConfig(
            temperature=temperature,
            max_output_tokens=max_tokens,
            stop_sequences=list(terminators),
            candidate_count=1,
            top_p=top_p,
            top_k=top_k,
            response_mime_type='text/plain',
            safety_settings=self._safety_settings,
            seed=seed,
        )
        chat = self._client.chats.create(
            model=self._model_name,
            history=copy.deepcopy(concordia_gemini.DEFAULT_HISTORY),
            config=config,
        )
        return read_reply(chat.send_message(message=prompt))

    def sample_text(
        self,
        prompt: str,
        *,
        max_tokens: int = language_model.DEFAULT_MAX_TOKENS,
        terminators=language_model.DEFAULT_TERMINATORS,
        temperature: float = language_model.DEFAULT_TEMPERATURE,
        top_p: float = language_model.DEFAULT_TOP_P,
        top_k: int = language_model.DEFAULT_TOP_K,
        timeout: float = language_model.DEFAULT_TIMEOUT_SECONDS,
        seed: int | None = None,
    ) -> str:
        del timeout
        room = max(max_tokens, MIN_OUTPUT_TOKENS)
        reply, note = self._ask(
            prompt, room, terminators, temperature, top_p, top_k, seed)
        if note['finish'] == 'MAX_TOKENS' and room < MAX_OUTPUT_TOKENS:
            first = note
            reply, note = self._ask(
                prompt, min(room * 4, MAX_OUTPUT_TOKENS), terminators,
                temperature, top_p, top_k, seed)
            note['asked_twice'] = True
            # Both calls are paid for, so the note counts both.
            for key in ('input_tokens', 'output_tokens', 'thought_tokens'):
                if first.get(key) is not None:
                    note[key] = (note.get(key) or 0) + first[key]
        self.last_note = note
        return text_utils.truncate(reply, delimiters=terminators)
