# Pipeline agent workflow

For a new source, use .agents/skills/pipeline-intake/SKILL.md. Keep implementation grouped by layer.
For the approved sales example use ./pipe run sales. The conversation agent starts it on the user's behalf and retains the job ID. Use ./pipe status JOB for progress. Surface a needs_input question and record the agreed clarification with ./pipe resume JOB --answer TEXT. A change of business contract requires a new approval and job.
For local repair use ./pipe check sales and ./pipe verify sales. Only a receipt from the local independent verifier accepts a candidate. The working slice supports a CSV sales contract and model-generated edits to the three declared transformation queries.

## Diagnostics

For job progress, a failed verification, a rejected delivery, or uncertain publication, follow .agents/skills/pipeline-diagnostics/SKILL.md. Start with the route that produced the run. The isolated repair agent receives the same procedure and a summary of the matching delivery.
