# Ask follow-ups and context limits

## Now

The reader's Ask keeps a conversation per paper, saved in `paper_ask_exchanges` (see
`backend/db/ask_history.py`): it survives closing the reader, and **Pin**, **Discard** and **New
chat** curate it. Only the current conversation (`in_chat`) is sent; pinned Q&As from earlier chats
are shown, not sent, and are indexed for search with the paper's notes. Each question is sent as: the paper
context (notes plus page-tagged text, verbatim and first, so providers can cache it), then the
earlier exchanges (question and answer text, oldest first), then the new question.

When the paper and the conversation pass the Ask budget (`RF_ASK_CONTEXT_TOKENS`, 90% of it less
the answer reserve):

- **OpenAI**: server-side compaction on the Responses API
  (`context_management: [{"type": "compaction", "compact_threshold": <budget>}]`, `store: false`).
  A compaction item in the reply is saved with that exchange, with the model and how many
  exchanges it covers, and sent back first in the next request, followed by the paper in full and
  the exchanges since. Discarding an exchange that a saved item covers drops that item, so the
  discarded text cannot come back inside a summary. It is used only with the model that made it. If the request is refused for
  compaction, Ask retries once without it, leaving out the oldest exchanges.
- **Anthropic, Gemini, Ollama**: the oldest exchanges are left out until the request fits, and the
  answer says how many.

The paper itself is never compacted or cut; if it alone is over the budget, Ask says so as
before.

## Later

- **Anthropic's server-side compaction** (beta `compact-2026-01-12`, `compact_20260112` edit) once
  it is confirmed for the models on the menu. It summarizes messages, not the system prompt, so the
  paper would need to move into the system prompt to stay verbatim.
- **Decision-model pruning** (the fast-jev-compaction idea): instead of dropping the oldest
  exchanges, score each earlier exchange with a decision model ("needed for the new question?")
  in one request and keep the top-ranked ones verbatim. Candidates on keys already configured:
  OpenAI's Decisions API (`gpt-6-luna`) and Gemini's (`gemini-decision-2`); rank rather than use a
  fixed threshold. Tabled until the plain version has been used.
