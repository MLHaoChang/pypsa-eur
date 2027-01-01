# OpenAI Guided round

The runner uses the app's provider presets and wire construction. Review the
questions without credentials using `python tools/run_assistant_live.py --list`
from `pypsa-gui/backend`. Cases with explicit expectations record individual
card, table, and answer checks. Review other answers against the saved template
facts and transcripts.

The default OpenAI model is the first recommendation in the app preset.
The cheaper comparison uses GPT-6 Luna. Price and token bounds were checked
against the provider's model documentation on 2027-01-01. The cap reserves the
documented full context at the long-prompt rate plus the allowed output before
each request. Actual reported usage settles at the applicable rate. An
unpriced model or request feature stays blocked.

- [GPT-6 Astra](https://developers.openai.com/api/docs/models/gpt-6-astra)
- [GPT-6.1 Sol](https://developers.openai.com/api/docs/models/gpt-6.1-sol)
- [GPT-6 Sol](https://developers.openai.com/api/docs/models/gpt-6-sol)
- [GPT-6 Luna](https://developers.openai.com/api/docs/models/gpt-6-luna)

The C fixture contains 12 conversations and 40 questions on ordinary template
projects, scenarios, reports, library entries, synthetic files, settings and
later follow-ups. The sample conversations contain no user project data.

Cross-wire continuation follows the app's durable conversation contract. Use
the profile switch on the same project through the app. Verify that the child
conversation receives checked facts and budget state and excludes the original
chat history. The existing offline durable-thread tests cover both compatible
and cross-wire paths.

The paid questions, default-model repeats, cheaper comparison and live
provider-switch run await an authorized account. No paid calls or live model
results are recorded here. Store authorized run evidence in the private
project channel.
