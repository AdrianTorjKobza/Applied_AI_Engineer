# Baselines

`main.json` is the approved run that every PR is compared against.

It does not exist until you promote your first good run:

```bash
eval-harness run --no-compare
eval-harness promote reports/run.json
git add baselines/main.json && git commit -m "Promote eval baseline"
```

Never edit `main.json` by hand. Promote a new run whenever you intentionally
change the prompt, the golden cases, the judge prompt or the model.
