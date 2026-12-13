# Watermark semantic lab

This is the original single-product example on the prepared Mac. For a portable exercise with a synthetic warehouse, use [Meridian](../meridian/README.md). The [sample shapes](sample/shapes.ttl), mapping and metadata are portable copies. The live files under `project/.watermark` and `env.sh` stay on the prepared machine.

Double-click **Run Lab.command** to run the prepared local demo. The demo queries an existing synthetic publication and tests four MCP tools. It makes no new deliveries. The [framework tutorial](Tutorial.md) explains how to build another project from scratch.

## Follow the evidence

1. Read [the semantic contract](project/semantic/returns_analytics/product.yaml). Predict the metric total using [the real publication via Ontop](ontop.json). The YAML cases use a separate test fixture.
2. Inspect [the RDF graph](sample/metadata.ttl) and [the SPARQL discovery result](discover.json). Which grouping keys does the metric advertise?
3. Compare [the R2RML mapping](sample/mapping.ttl) with the CSV in ontop.json. Each row has one identifier containing store and product. The source is DuckDB.
4. Inspect [the query receipt](query.json). Three store/product rows become two store totals. Compare the run ID across query.json, discover.json and ontop.json. These files are saved evidence from setup. The launcher shows live results.
5. Start a terminal here and run the following.

```sh
source ./env.sh
watermark semantic query returns_analytics --metric returned_units --filter product=kettle
watermark semantic query returns_analytics --metric returned_units --group-by customer
```

Expect three kettle units, then an unsupported dimension error. Sourcing env.sh changes your shell directory to project and configures the local checkout, Java and Ontop. The paths are specific to this Mac. To change the publication, see the tutorial's recovery exercise.

## Agent interface

[agent.py](agent.py) exposes discover_metrics, explain_metric, query_returned_units and browse_returns over MCP stdio. The command for a local MCP client is the absolute path to [agent.sh](agent.sh), with no arguments. It is not registered globally. [test_agent.py](test_agent.py) launches a real MCP client and checks the tools without using an LLM. The agent runtime is a separate Python 3.12 environment pinned in agent-requirements.txt.

The tools restrict calls to this local project and its one metric. Keep the data synthetic. The wrapper does not provide remote authentication, isolation from other local users or a network service.
