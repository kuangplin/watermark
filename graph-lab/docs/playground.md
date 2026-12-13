# Original Graph Lab playground

[Return to the project guide](../README.md). Paths on this page are relative to the project root. These exercises use the independent in-memory fixture.

## First review

1. Open Playground and select **Interpret question**. Follow Next step through the evidence. Export evidence saves a run as JSON. Each trace is a view into lab.py's answer function. The displayed tool names are logical steps.
2. Read retail.ttl and metrics.yml side by side. NetSales points to a formula identifier. SPARQL resolves the certified model, dimensions, source, grain and calendar join. Python permits only the modeled join and approved dimensions. SQL uses parameter binding for filter values. Changing an alias requires no new SQL.
3. Read seed.sql. The in-memory warehouse regenerates 12,012 lines, including 12 cancellations. The latest complete week runs Nov 29 through Dec 5. The previous week runs Nov 22–28. The clock is fixed at Dec 12, 2026. Returns reduce the original sale period. Net sales are in whole USD.
4. Trace one record in Knowledge graph. mapping.ttl supplies the customer template and literal field. retail.ttl asserts the order and buyer link. OWL RL infers the inverse. shapes.ttl checks the resulting graph. The separate invalid example adds an order with no buyer.
5. Review the benchmark in evaluate.py. Expectations come from fixture arithmetic. The symmetric East and West splits cannot detect a swapped region. These cases measure the supported grammar and totals, not arbitrary language accuracy or real access control.

## Try breaking it in a copy

* In metrics.yml remove the cancelled-line filter by setting filter to "TRUE". Predict which tests fail. Both queries share the formula and filter, so reconciliation can pass even with the wrong business rule. Run evaluate.py and compare with the original.
* Append `INSERT INTO calendar SELECT * FROM calendar LIMIT 1;` to seed.sql. Inspect the failed comparability and reconciliation checks. The control totals read fact_sales directly. Revert before the next experiment.
* Delete the inverseOf triple in retail.ttl. The missing buyer should fail SHACL. Restore it and add "turnover" to the NetSales aliases. Restart and ask “Online turnover last week”.
* Add a sixth metric for gross sales minus discounts. Define its alias, model and formula in retail.ttl, the expression in metrics.yml and display name in lab.py. Write an expectation for online sales before returns of $379,000 versus $415,000.

## Boundaries

This local teaching server exposes the mock tables and selected source files to anyone using the machine. Keep all data synthetic. It has no authentication, MCP server, LLM, external triple store or production policy enforcement. The graph is RDFLib in memory. The R2RML reader implements only the example mapping. PROV-O is generated per run and retained only in exported evidence. The ingestion watermark is simulated. The benchmark runs a single governed implementation. There is no comparison against a live model.

## Graph workspace

Graph Lab opens on the interactive light canvas. Select Finance, fact_sales or a breakdown node to inspect its context. Online and Store rerun the same metric with a channel filter. Use the magnifying glass for examples and the layers menu for Playground, Knowledge graph, Warehouse, Evaluations and Guide. Click Graph Lab to return.

Run in the inspector executes the displayed fixed SPARQL template against RDFLib. The top Run uses the question grammar and DuckDB. The graph combines model metadata with grouped SQL results. The 48-second player replays six recorded stages at eight seconds each, independent of actual execution time. Select the total comparison to open the detailed trace and export evidence.
