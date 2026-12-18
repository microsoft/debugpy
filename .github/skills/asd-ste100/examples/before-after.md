# Before / After Examples

## Part 1 — Rule illustrations

These illustrate ASD-STE100 rules. They are not quotes from the standard. See the [writing-rule summary](../references/writing-rules.md) for sources.

| Rule | Before | After | Why |
|---|---|---|---|
| One meaning per word | "Verify that the connections are correct." / "Check that the connections are correct." / "Confirm that the connections are correct." | "Make sure that the connections are correct." / "Make sure that the connections are correct." / "Make sure that the connections are correct." | Three near-synonyms for the same action and object force the reader to guess whether they mean the same thing. |
| One part of speech per word | "Oil the valve." | "Apply oil to the valve." | If "oil" is approved only as a noun, using it as a verb breaks the one-word-one-role guarantee. |
| Precise verb meaning | "Follow the safety instructions." | "Obey the safety instructions." | "Follow" can mean "come after" or "obey" — STE picks the unambiguous one. |
| Simple tense only | "We have received the technical reports from HQ." | "We received the technical reports from HQ." | Present perfect adds a second parse ("received, and still relevant now?") that simple past avoids. |
| Verb, not noun | "Perform an inspection of the filter." | "Inspect the filter." | The noun form hides the action and adds a filler verb that carries no meaning. |
| No phrasal verbs | "Take off the access panel." | "Remove the access panel." | "Take off" also means "depart" and "deduct" — the two words together do not predict the meaning. |

## Part 2 — Applied to Human-Facing Text

These original examples show how to make technical text easier for people to understand. They are illustrations, not quotes from any real system.

Word counts below are whitespace-separated tokens (`text.split()`), punctuation not counted separately. A different tokenizer will produce a different number.

### Example A — Technical explanation

**Before:**
> This tool will attempt to synchronize state across the various backends that have been configured, and if a conflict is detected it may resolve it automatically depending on the strategy that has been set, or otherwise it will surface the conflict for manual review.

**Violations flagged:**
- Two instructions in one sentence (sync + resolve/surface).
- Present perfect in the relative clauses ("have been configured", "has been set").
- 44 words, far over the 25-word descriptive cap.

Note what is *not* flagged: "will attempt to" and "may resolve". Those are hedges, not violations. The tool is not promised to succeed, and the rewrite must not promise it either.

**After:**
> The tool tries to synchronize state across the configured backends. If it finds a conflict, it may resolve it automatically, depending on the configured strategy. If it does not resolve the conflict, it reports the conflict for manual review.

The last sentence branches on whether the conflict was resolved, not on what the strategy allows. That is what "or otherwise" meant in the original: the fallback covers a permitted resolution that still did not happen.

### Example B — Error message

**Before:**
> An error may have occurred while processing your request due to a possible mismatch in the expected data format, which could be caused by an outdated client version.

**Violations flagged:**
- One sentence carrying three separate claims (an error occurred, a format mismatch, a client version).
- 28 words, over the descriptive cap.

Not flagged: "may have occurred" and "could be caused by". The message is written by a system that does not know what went wrong. Both hedges are accurate reporting of that ignorance.

**After:**
> An error may have occurred while processing your request. The cause may be a data format that does not match the expected format. An outdated client version could cause the mismatch.

**This example is the reason the modality rule exists.** An earlier version of this file rewrote the first sentence as "The request failed", and the third as "an outdated client **is the most common cause**". Both read better. Both are wrong: the first asserts a failure the system only suspects, and the second invents a frequency claim that appears nowhere in the input. A rewrite that supplies a cause, a frequency, or a mechanism has stopped being a rewrite.

Note also that "may have occurred" keeps a compound verb form that the simple-tense rule would otherwise remove. **When the tense rule and the modality rule conflict, modality wins** — dropping the auxiliary here would delete the uncertainty along with the tense.

### Example C — Procedure for a person

**Before:**
> After the backup job has completed, and only if it finished without errors, download the backup file, though a timeout may produce a partial file.

**Violations flagged:**
- Present perfect ("has completed") and stacked conditions.
- One sentence combines the action, its condition, and a warning.

**After:**
> Download the backup file only after the backup job finishes without errors. A timeout may produce a partial file.

The rewrite keeps the condition and the uncertainty. It does not add a new action.

### Example D — README prose (STE-flavored mode)

**Before:**
> The debugger will seamlessly leverage `sys.monitoring` on Python 3.12 and later by default; you can opt out of this behavior by setting `DEBUGPY_USE_SETTRACE=1`, which forces the debugger to fall back to `sys.settrace`.

**Violations flagged:**
- Marketing language ("seamlessly").
- Semicolon joining two separate ideas.
- Phrasal verb ("fall back to").
- More than 25 words in one descriptive sentence.

**After:**
> On Python 3.12 and later, debugpy uses `sys.monitoring` by default. To use `sys.settrace` instead, set `DEBUGPY_USE_SETTRACE=1`.

The rewrite keeps the version range, the default behavior, and the exact setting that changes it. It does not add a performance claim.

## How to Read These Examples

Part 1 shows the actual rules this skill is built on. Part 2 shows how the same discipline — one meaning per word, active voice, simple tense, one instruction per sentence, and explicit conditions — can make technical text easier for people to understand.
