-- Description reads: keep the tokens each call used, so the cost is measured and not estimated
-- (docs/DESCRIPTION_INTELLIGENCE.md; worker/tools/description_coverage.py).
--
-- The ledger still holds no text, response or secret: two counters from the provider's usage. Nullable:
-- the runs before this migration, a failed call without a response and providers that report no usage
-- (claude_cli, local) stay null. The worker keeps a positive answer about the columns and asks again every 10 minutes
-- while they are missing, so it can be updated before or after this migration.
--
-- Rollback: `alter table public.description_llm_runs drop column input_tokens, drop column output_tokens;`
-- and `update public.app_config set value = value - 'read_stored' where key = 'description_facts';`

set local lock_timeout = '5s';

alter table public.description_llm_runs
  add column if not exists input_tokens integer check (input_tokens is null or input_tokens >= 0),
  add column if not exists output_tokens integer check (output_tokens is null or output_tokens >= 0);

comment on column public.description_llm_runs.input_tokens is
  'Input tokens the provider reported for this call; null when it reported none.';
comment on column public.description_llm_runs.output_tokens is
  'Output tokens the provider reported for this call; null when it reported none.';

-- The pass that reads what the enrichment never did (worker/pipeline/description_reads.py) is born off:
-- only an explicit true turns it on, from /admin/config. Added only if missing; the other keys stay as they are.
update public.app_config
   set value = value || '{"read_stored": false}'::jsonb
 where key = 'description_facts' and jsonb_typeof(value) = 'object' and not (value ? 'read_stored');
