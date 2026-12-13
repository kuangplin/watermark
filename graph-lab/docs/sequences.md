# What runs, in order

[Project guide](../README.md) · [Vocabulary](layers.md) · [Recovery guide](../Retail/department/README.md)

## 1. Create the warehouse

[bootstrap](../Retail/department/publish.py) is a one-time authoring step. It runs the public Watermark CLI in a dedicated directory. The normal review button starts at step 2.

```mermaid
sequenceDiagram
    participant B as Bootstrap
    participant S as Source DuckDB
    participant W as Watermark CLI
    participant D as Published DuckDB
    B->>W: Initialize project if absent
    B->>S: Run seed.sql if source is absent
    loop Each product without a completion marker
        B->>S: Inspect schema and sample two rows
        B->>W: Create template if needed
        B->>B: Write contract, SQL, tests and ordered CSV
        B->>W: Build and verify examples
        B->>W: Deploy release and run delivery
        W->>D: Commit checked refined rows and publication record
        B->>W: Verify local environment
        W-->>B: Exit status and evidence
        B->>B: Mark completed only on success
    end
```

The template is generic. The scaffold replaces its equipment fields with the retail schema and writes replay and rejection examples. A failure stops that loop. The local command log (Retail/department/project/commands.jsonl) includes earlier failed attempts. A local marker only skips repeated bootstrap work. Live eligibility is checked again on every run.

## 2. Review and compare two calculations

```mermaid
sequenceDiagram
    actor User
    participant UI as Department.tsx
    participant API as server.py
    participant R as run.py
    participant W as Watermark
    participant D as DuckDB
    participant O as Ontop
    User->>UI: Open the department workspace
    UI->>API: GET /api/department
    API-->>UI: Last published trace
    User->>UI: Run and verify
    UI->>API: POST /api/watermark with department action
    API->>R: Start a bounded Python process
    R->>R: Take writer lock and check signed files and cutoffs
    R->>W: Read active releases and reports
    R->>D: Check run IDs and compare deliveries both ways
    R->>R: Build mappings, validate keys, dates, SHACL and lineage
    R->>D: Execute total and seven grouped SQL reports
    D-->>R: Aggregate values
    R->>R: Close Python DuckDB connection
    R->>O: Send ontology, R2RML and query.rq
    O->>D: Execute generated native SQL over JDBC
    D-->>O: Sale and optional refund rows
    O-->>R: CSV bindings, query ID and native SQL log
    R->>R: Recheck files, reduce bindings and compare every group
    R->>W: Confirm unchanged releases and runs
    R->>R: Validate trace, stage and rename
    R-->>API: Successful process exit
    API-->>UI: Validated trace
    UI-->>User: Measures and supporting evidence
```

**Why close the first connection?** Python and the Ontop JVM open the file in different processes. Closing the Python connection permits JDBC access. Rechecking source versions catches changes during the gap. It cannot provide a distributed snapshot.

**Why two SQL tabs?** The metric compiler expands approved formulas into aggregate SQL. Ontop translates a graph traversal into another query. The verifier rebuilds amounts, distinct counts and ratios from the traversal. It rejects disagreeing sale attributes, duplicate eligible refunds, missing or repeated groups and numerical mismatches.

## 3. Publish, fail and recover

```mermaid
sequenceDiagram
    participant A as UI, CLI or Airflow
    participant R as Review worker
    participant F as Local files
    A->>R: Run the same entry point
    R->>F: Try exclusive writer lock
    alt Lock held or validation fails
        R-->>A: Fail without replacing trace.json
    else All checks pass
        R->>F: Write .pending and history copy
        alt Process exits before rename
            F-->>A: Previous trace remains visible
            A->>R: Retry from the beginning
        else Process completes
            R->>F: Replace trace.json atomically
            R-->>A: Return new query ID
        end
    end
```

The filename **trace.json** is the publication boundary. History may contain interrupted candidates. A crash after rename but before the caller sees success could lead to another run and another query ID. The lab makes no exactly-once delivery guarantee.

## 4. What a scheduled run changes

[rehearse.sh](../Retail/department/rehearse.sh) creates a temporary Airflow home, copies the [DAG](../Retail/department/schedule.py), migrates the metadata database and runs a bounded scheduler. The Mac worker uses [exec](../Retail/department/mac_runner.py) to avoid a fork startup problem. One BashOperator calls the same run.py with one retry configured. The task reviews existing data. It does not ingest new source files. Check the final DAG state, since exiting a scheduler by itself proves nothing about task success.

## 5. How the original playground differs

```mermaid
sequenceDiagram
    actor User
    participant API as Graph Lab
    participant L as lab.py
    participant G as RDFLib
    participant D as In-memory DuckDB
    L->>G: On startup load RDF, infer, validate and resolve catalog
    User->>API: Ask for online net sales last week
    API->>L: Pass question and simulated freshness
    L->>L: Parse fixed grammar and select certified model
    alt Ambiguous or unsupported
        L-->>API: Return reason without a numerical answer
    else Supported
        L->>D: Query fiscal calendar, groups and control totals
        D-->>L: Amounts and coverage
        L->>L: Verify and create PROV-O evidence
        L-->>API: Verified answer or qualified result
    end
    API-->>User: Step-by-step trace
```

[Playground exercises](playground.md) use their own model and calendar. The three-product [Watermark workspace](../Retail/README.md) instead calls the CLI through [Retail/tools.py](../Retail/tools.py). Its Metric studio previews drafts and does not deploy them.
