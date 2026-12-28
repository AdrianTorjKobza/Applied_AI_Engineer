Answer the user's question about their finances for {{ period }}{% if is_partial %} (month in progress: day {{ days_elapsed }} of {{ days_in_month }}){% endif %}.
Answer in at most 120 words. List the metric ids you used in "metric_ids". Offer up to 3 short follow-up questions in "follow_ups".
If the metrics do not contain the answer, say so honestly and suggest what the user could check.

METRICS (id | label | value)
{% for m in metrics %}
{{ m.id }} | {{ m.label }} | {{ m.display }}
{% endfor %}

OPEN ANOMALIES
{% for a in anomalies %}
- [{{ a.type }}] {{ a.summary }}
{% else %}
- none
{% endfor %}

RECENT CONVERSATION
{% for turn in history %}
{{ turn.role }}: {{ turn.content }}
{% else %}
(none)
{% endfor %}

QUESTION: {{ question }}
{% if feedback %}

Your previous answer was rejected by the fact-checker for these reasons. Fix them:
{% for item in feedback %}
- {{ item }}
{% endfor %}
{% endif %}
