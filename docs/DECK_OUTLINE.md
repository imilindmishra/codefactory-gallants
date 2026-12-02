# Deck outline

One slide per heading. The judging weight each slide serves (PROMPT.md 1) is in brackets. Every
figure on a slide is taken from the evidence file named beside it, at the time the deck is built.

1. **Click Task Factory**: one line from `docs/BRIEF.txt`; the repository and pinned commit.
2. **The problem**: hand-written tasks don't scale; model-written tasks are unchecked. [Practical
   impact]
3. **LLMs propose, code decides**: the stage diagram from TECHNICAL.md "Design". [Originality and
   engineering]
4. **Gates and levels**: G1-G12 and what each level proves; ship at L4. [Accuracy and validation]
5. **A shipped task**: its instruction, requirements and `card.html`. [Working implementation]
6. **Tests that catch mistakes**: G6 wrong implementations and G7 mutation scores, raw and triaged,
   from each task's `G7.json`. [Accuracy and validation]
7. **It cannot be gamed**: the static exploit suite (`G10_static.json`), the red team, and the
   stated ceiling. [Accuracy and validation]
8. **Five different tasks**: subsystem, target mistake and the cross matrix from
   `reports/selection.json`. [Meaningful variation]
9. **The funnel**: proposed to selected, rejection reasons and cost, from `reports/funnel.html`
   and `reports/cost.jsonl`. [Practical impact and clarity]
10. **Reproducible**: `make verify` with no key and `make reproduce`, with their output lines.
    [Working implementation]
11. **Models and agents**: the table from TECHNICAL.md "Models and agents used". [Required]
12. **Limits and next steps**: TECHNICAL.md "Limits"; a second adapter (plan 9.1). [Clarity]
