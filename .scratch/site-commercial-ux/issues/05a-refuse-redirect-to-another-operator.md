# Refuse a live-lookup redirect to a different or unknown operator

Status: ready-for-agent

When a live lookup is redirected to another operator's listed host, the document is still parsed with the asked host's profile (rules, currency, periods), so values can be read by the wrong rules. Older than #3043.

**Fix before the first real host is listed** (security view, #3043 comment 7938300856): refuse the redirect (`live_fetch_redirect_refused`) when the answering host's operator differs from the asked host's, or is unknown. Redirects within one operator's listed hosts stay allowed. Do not parse with the answering host's profile: the user approved a card naming the asked operator.
