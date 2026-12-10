# controller

Build jobs, candidate verification, repair and installation.

## Directory map

| Entry | Purpose |
|---|---|
| [__init__.py](__init__.py) | Coordinate approved worker edits, independent verification and product installation. |
| [agent.py](agent.py) | Build the provider-independent request for a model proposed SQL revision. |
| [jobs.py](jobs.py) | Persist build state and coordinate concurrent access to local jobs. |
| [runner.py](runner.py) | Drive resumable build jobs from pinned contract through verified installation. |
| [verifier.py](verifier.py) | Invoke the independent local verifier in the approved job bundle. |
