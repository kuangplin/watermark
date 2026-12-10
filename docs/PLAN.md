# How to maintain a work plan

Before a multi-step change, the coordinating agent creates a new Markdown file under `docs/plans/` with a unique task name such as `add-weather-source-20261209.md`. Use lowercase letters, digits and hyphens. Create the file exclusively or choose a different name if it exists. These local files survive a restart and Git ignores them. A new clone starts empty.

Give the file a heading naming the outcome. Write the steps and their acceptance checks before editing code. Update the matching step when work begins, a blocker appears, or a check produces evidence. For example:

```markdown
# Import weather observations
- [~] Prove a replay preserves the daily total
  Run the same delivery twice and compare the published rows.
- [ ] Check an interrupted publication
```

The markers mean planned `[ ]`, working `[~]`, blocked `[!]` and verified `[x]`. Put evidence beneath each step, indented by two spaces.

At handoff, give the next agent the exact plan path. Resume only the plan for that task. For a separate task, start a fresh file. Each coordinator updates its own file. The floating panel shows a single plan at a time. When several plans are open, select one by name. Its URL can be shared within the same checkout.

After reporting completion, retain durable results in the relevant tests, documentation or verification receipt, then remove only that task's plan. Leave blocked or interrupted plans in place for resumption.
