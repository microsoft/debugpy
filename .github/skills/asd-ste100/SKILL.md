---
name: asd-ste100
description: "Use when writing or rewriting human-facing English that is dense, ambiguous, or hard to understand, or when the user asks for an STE100 rewrite. Apply its clarity rules to chat replies and other text a person will read. Never use it for text written only for another agent. Not for creative or marketing copy."
---

# Simplified Technical English (ASD-STE100)

ASD-STE100 is a controlled-language standard built by the aerospace and defense industry (ASD, the AeroSpace and Defense Industries Association of Europe) to stop maintenance technicians from misreading English instructions. The standard removes the two biggest sources of misreading: words with more than one meaning, and sentences with more than one possible structure.

This skill applies that discipline to English that a person will read. Use it to make chat replies, explanations, procedures, and other human-facing text clear and direct. The goal is understanding, not shorter text.

Use this skill only for content intended for a human reader. Do not apply it to agent-only prompts, tool descriptions, handoffs, or other text written only for another agent. Follow the repository's instructions and formatting rules. Preserve exact debugger terms, API names, command syntax, and version or platform qualifications.

This skill was ported from [microsoft/pyrx at `2638a82785cf26c6490ca4cb163788981b282533`](https://github.com/microsoft/pyrx/tree/2638a82785cf26c6490ca4cb163788981b282533/.github/skills/asd-ste100). The Pyrx version adapts [danyuchn/asd-ste100-skill](https://github.com/danyuchn/asd-ste100-skill/tree/c5026c9e262e62bf8c500a46a195a92b2469765f) by Dustin Yuchen Teng. See the [MIT license](LICENSE).

## When to Use This Skill

- A chat reply, explanation, or instruction for a person reads as dense, jargon-heavy, or ambiguous.
- You are composing human-facing text and want to use plain words, clear sentences, and explicit conditions.
- The user asks for an STE100 rewrite or asks you to explain which rules a text breaks.
- You want a **before/after** comparison showing exactly which rule was violated and how the rewrite fixes it. Ask for it — the default output is the rewritten text alone (see Output Format).

This skill is not for creative or marketing copy — STE is deliberately flat and literal. Do not apply it to text where voice, nuance, or persuasion is the point.

## Two Modes

Pick a mode before rewriting. If the user does not say which, infer it from the text type. Keep the choice internal unless the user asks for the rule table (see Output Format).

**Strict** — procedures, safety text, and other human-facing content where a wrong reading has a cost. Apply every rule below, including the hard length caps and one-word-one-meaning discipline.

**STE-flavored** — chat replies, READMEs, PR descriptions, changelogs, explanatory prose. Apply the structural rules in full and treat the lexical rules as advisory (see Core Rewrite Rules for that split). In practice that means keeping the sentence length caps, active voice, simple tenses, no phrasal verbs, no semicolons, no nominalization and no marketing adjectives, while dropping the one-word-one-meaning lockdown: prose needs some range, and a strict rewrite of prose reads as a personality transplant rather than a clarification.

The two modes and the structural/lexical split are the same distinction seen from two directions. The split says which rules this skill can verify without ASD's dictionary. The modes say which of them to enforce for a given kind of text.

## Source and Scope

This skill draws on the **rule categories** of ASD-STE100 Issue 9 (January 2025), including word choice, grammar, sentence structure, and style. See the [writing-rule summary](references/writing-rules.md) for examples and sources.

This skill does not include the official standard or its dictionary. The MIT license covers the skill, not ASD's publication.

Instead, this skill applies the *underlying principle* (pick the plainest, most common word available and use it the same way every time) rather than checking against a fixed word list. When exact ASD-approved wording matters (e.g. actual aircraft maintenance documentation), get the standard and check word-by-word against the real dictionary. Request it from the [official downloads page](https://www.asd-ste100.org/STE_downloads.html) — note that this is a request form that emails you a link, not a direct download.

## Core Rewrite Rules

STE's rules divide into two kinds, and this skill can only fully deliver one of them. **Structural rules** are self-contained: they describe sentence shape, and you can apply them from the description alone. **Lexical rules** are defined entirely by the official ~900-word dictionary, which this skill deliberately does not reproduce (see Source and Scope). Without that dictionary, the lexical rules degrade from a checkable standard into a preference for plain words.

Apply the structural rules with confidence. Use the lexical rules as guidance, but do not claim dictionary compliance you cannot verify. Explain this limitation if the user asks about compliance.

### Structural rules — apply these

| Rule | Do | Don't |
|---|---|---|
| Active voice | "The agent deletes the file." | "The file is deleted (by the agent)." — unless the actor is genuinely unknown or irrelevant |
| No phrasal verbs (Rule 9.3) | "Remove the panel." / "Start the job." | "Take off the panel." / "Spin up the job." — a two-word verb has meanings the parts do not predict |
| One instruction per sentence | "Open the file. Read line 3." | "Open the file and read line 3, then check if it matches." |
| Sentence length | ≤20 words for instructions/procedures, ≤25 words for descriptions | Long compound/subordinate-clause sentences |
| No semicolons (Rule 8.1) | Split into separate sentences | Any semicolon at all — STE bans the mark outright, not only as a clause join. (Rule 8.1 permits every other standard punctuation mark. The em dash is *not* banned by STE, though it often signals a sentence that should be split.) |
| Noun clusters | ≤3 words stacked as a noun phrase ("fuel pump valve") | 4+ word noun stacks ("high pressure fuel pump inlet valve assembly") |
| No ellipsis | Keep the subject, verb, and article explicit even if it reads longer | Drop words to save space ("Files not backed up will be lost" → ambiguous which files) |
| Keep modality | "The request **may have** failed." stays "may have" | Promote a hedge to a fact ("The request failed.") or invent a certainty the source did not state |
| Paragraph limits | One topic per paragraph, ≤6 sentences | Multi-topic paragraphs |
| Lists for sequences | Use a numbered or bulleted list for 3+ steps or conditions | Bury a sequence inside one prose sentence |

### Lexical rules — direction of travel only

| Rule | Do | Don't | Why it is weaker here |
|---|---|---|---|
| One word, one meaning | Pick one verb for one action and reuse it every time (e.g. always "check", never mix "check"/"verify"/"confirm" for the same action) | Rotate synonyms for the same idea across a document | Consistency within a document is checkable. Which word is the *approved* one is not, without the dictionary. |
| One part of speech per word | "Apply oil to the valve" (oil = noun) | "Oil the valve" (oil = verb) | Whether "oil" is approved as a noun only is a dictionary fact. Prefer the noun form when both read equally well. Do not claim compliance. |
| Verb, not noun (Rule 3.7) | "Analyze the log." | "Perform an analysis of the log." — a noun form of an action makes the sentence longer and hides who acts | Rule 3.7 says "use an **approved** verb to describe an action." Preferring the verb form is safe to apply anywhere. Knowing which verb is the approved one needs the dictionary. |
| Domain terms | Keep necessary technical nouns/verbs, but define them once if not common English (STE allows a project-specific glossary beyond its base dictionary) | Use jargon without ever defining it | The glossary allowance is real STE, but the base dictionary it extends is absent. |

### Simple tenses — apply with one exception

STE permits infinitive, imperative, simple present, simple past, simple future, and past participle as adjective. It excludes present perfect and other compound forms: "we received the report", not "we have received the report".

Aircraft manuals never need present perfect, so the exclusion costs the standard nothing. Other text is not always so lucky. "The job has completed" (and its output is available now) and "the job completed" (at some past point) are different statements, and status text frequently needs the first. **Where the compound form carries information the simple form cannot — current relevance, or a hedge as in "may have failed" — keep it and flag the departure.** Elsewhere, follow the rule.

## Scan Checklist

These six habits cover most of what makes machine-written English hard to parse. Each one is mechanical: you can point at the exact word or punctuation mark that breaks the rule, with no judgment call. Scan for all six before you rewrite anything.

1. **Synonym rotation** — the same thing gets several names in one document ("the user", "the customer", "the client"). The reader cannot tell whether they are one thing or three. Fix: pick one name, use it every time.
2. **Hedge stacking** — helper verbs and qualifiers pile up until the sentence asserts nothing ("it is important to note that this may potentially help to improve"). Fix: state the claim, or delete it.
3. **Nominalization** — an action frozen into a noun ("perform an analysis of", "provides assistance to"). Fix: use the verb ("analyze", "helps").
4. **Marketing adjectives** — words that claim quality instead of showing it: seamless, robust, powerful, cutting-edge, effortless, blazing-fast. Fix: delete, or replace with the measurement that earns the claim.
5. **Run-on sentences** — several ideas joined by semicolons or em dashes. Fix: one idea per sentence.
6. **Soft phrasal verbs** — spin up, reach out, dive into, kick off. Fix: use the single plain verb (start, contact, read, begin).

## Process

1. Pick the mode (Strict or STE-flavored). Say which only when the user asked for the rule table — see Output Format.
2. Understand the user's request and the facts the answer must convey. For a rewrite, read the input text before changing it.
3. Check the draft sentence by sentence against the Core Rewrite Rules and the Scan Checklist. In STE-flavored mode, treat the lexical rules as advisory. The linter uses the same checks in both modes. It reports possible synonym rotation, but only you can tell if two words name the same action. Pass `--disable synonym-rotation` to skip this check. For an optional mechanical first pass, run `.github/skills/asd-ste100/scripts/ste-lint.py` from the repository root with Python. It accepts stdin or file arguments and `--json` for structured output. It checks semicolons, sentence length, phrasal verbs, nominalization, marketing adjectives, synonym rotation, dangling conjunctions in supported list items, passive voice, and compound tenses. It never flags hedges or modality. `--baseline N` tolerates N hard violations and `--disable rule1,rule2` silences named rules. A clean lint result does not prove that the rewrite preserves meaning. Do not run the linter on every chat reply.
4. Rewrite each flagged sentence to fix the violation while preserving the original meaning exactly. If a rewrite would drop necessary precision (a safety condition, a scope qualifier, a number), keep the longer phrasing and flag it instead of silently simplifying.
   - **Check modality before you commit to a rewrite.** Hedges ("may", "could", "sometimes", "is likely to") carry the author's confidence, and confidence is content. A shorter sentence that upgrades a hedge to a fact is not a simplification — it is a different claim. This is the most common way a well-intentioned STE rewrite goes wrong, because hedges are exactly what a length cap tempts you to cut.
   - Never add a fact the source did not state. A rewrite that reads better because it supplies a cause, a frequency, or a mechanism has stopped being a rewrite.
5. Output the rewritten text (see Output Format). Keep the mode choice and the rule analysis internal unless the user asked to see them.
6. If text submitted for a rewrite already complies, say so. For a chat reply, answer the question even when the draft needs no changes.

## Output Format

**For a rewrite request: return the rewritten text, and nothing else.** Do not add a preamble about this skill, a mode announcement, a violation count, a summary of what changed, a rule table, or a closing offer to explain further.

**For a chat reply: answer the person's request directly.** Use these rules to make the answer easy to understand. Do not return only a rewrite when the person asked a question that needs an answer.

For a rewrite request, if step 4 kept a longer phrasing on purpose, add a single line after the text, prefixed `Kept as-is:`, naming the phrase and the precision that would have been lost. Omit the line when there is nothing to report.

**On request: the rule table.** When the user asks to see the reasoning — "show the diff", "which rules did it break", "explain the changes", "before/after" — output this table instead:

```markdown
| Rule violated | Original | Simplified |
|---|---|---|
| Present perfect tense | "We have received your request." | "We received your request." |
| Noun cluster (4+ words) | "the agent task queue priority handler" | "the handler that sets task-queue priority" |

Mode: Strict. 7 violations found.
```

Follow the table with a one-line note on anything you deliberately did **not** simplify, and why (usually: simplifying would lose required precision).

## Boundaries

**Will:**
- Rewrite ambiguous or dense English into short, single-meaning, active-voice sentences.
- Return the rewritten text alone by default, and name the rules it applied when the user asks.
- Preserve every fact, condition, and scope qualifier in the original.
- Preserve the strength of every hedge, and add no claim the source did not make.
- Suggest a one-line glossary entry for domain terms that must stay.

**Will not:**
- Reproduce ASD's official standard or dictionary. Use the official download as the source of truth for exact approved wording.
- Simplify creative, marketing, or persuasive copy where voice and nuance are the point.
- Silently drop a safety condition, exception, or scope qualifier to shorten a sentence — it will flag the trade-off instead.
- Convert "may have failed" into "failed", or "could be caused by X" into "X is the cause" — losing a hedge changes the claim.
- Guarantee an aerospace/defense-grade STE-compliant document. This is a general-purpose clarity tool inspired by STE, not a certified STE authoring tool.
- Make weak content true or useful. STE fixes the *form* of a text, not its substance. A hollow paragraph rewritten under these rules becomes a clean, short, well-punctuated hollow paragraph. If the text has nothing to say, no rewrite fixes that — say so instead of polishing it.
- Shorten past the point of clarity. Cutting words is not the goal. Removing ambiguity is the goal. Past a certain point compression starts costing the reader time rather than saving it, so stop when the sentence is unambiguous, not when it is shortest.

## Additional Resources

- **[Writing rules](references/writing-rules.md)** — summary of rule categories and dictionary structure, with links to official and secondary sources.
- **[Before and after](examples/before-after.md)** — worked examples of clear human-facing technical text.
- **[Linter](scripts/ste-lint.py)** — deterministic, stdlib-only linter for the structural rules, plus a check for possible synonym rotation within each file. It skips fenced code, including fences that open on a nested list item marker. It also skips indented code blocks in list items and table cells past the header width. It skips `<pre>` blocks and HTML comments, even inside raw HTML blocks. It skips hidden attributes in inline HTML and raw HTML blocks, even when an attribute spans lines. It skips link reference definitions and hidden identifiers in resolved reference links, even across lines. It skips Markdown link labels that contain only a URL. The sentence-length check reads punctuation in other visible link labels and strikethrough text. It ignores the backslash that marks a Markdown hard line break. It skips inline formatting tags, inline link destinations, and task-list checkboxes. When checking a supported list item for a dangling conjunction, it includes paragraph continuations without indentation. The linter exits with code 1 when hard findings exceed `--baseline` (default 0). Advisory findings (passive voice, compound tenses, possible synonym rotation) do not count toward that limit. Use `--disable` to silence named rules. The compound-tense check leaves modal phrases like "may not have failed" alone, even with emphasis or line breaks. The [edge-case fixture](examples/linter-edge-cases.md) has two intentional violations.
