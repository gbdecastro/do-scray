# CISMETRO admissions crawler

Source: https://www.cismetro.com.br/convocacao-de-candidatos-para-admissao/

- App: `python -m diario_oficial.apps.cismetro` (busca `BOITUVA` por padrão).
- Run via `diario_oficial.jobs` in the existing orchestrator.
- Reuses JSON state and Telegram notifications; it never downloads linked files.
- Discovers direct PDF links and Google Drive file links present in HTML anchors.
- Renders the listing page with headless Chromium because the site returns HTTP 520 to plain `requests` clients.
- Do not bypass CAPTCHA or interactive access challenges; report those as crawler failures.
- The default `BOITUVA` match is an attention signal, not confirmation of a personal summons.
- Match `BOITUVA` only against the visible link label and file URL.
- Telegram must say that something related to Boituva was published and invite manual verification; it must not claim the monitored person was summoned.
- Telegram links directly to the file published by CISMETRO; no CISMETRO PDF is saved locally.
- Tracks processed document URLs to avoid duplicate notifications.
- If no links are discovered, raises an error rather than reporting no summons.
- If documents are published through iframe, JavaScript or another download host, update discovery with a tested HTML fixture.
- Verify actual CISMETRO page behavior before relying on this crawler for official monitoring.
