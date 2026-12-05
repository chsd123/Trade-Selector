# Copilot instructions

- Keep this project 100% local and deterministic. Do not add external API,
  network, telemetry, or cloud-service dependencies or calls.
- Use the local CSV files in `data/` as the source of product and client
  records. Keep matching and scoring rules explicit, predictable, and
  reproducible.
- Preserve the CSV column names and document any intentional schema changes
  in the code that reads them.
- Prefer small, focused Python changes and standard library functionality;
  use pandas for local tabular data processing.
