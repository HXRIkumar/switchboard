"""The student's chat template, with one change.

Qwen3.5's template drops the empty thinking block from every turn before the customer's last message.
In training, a whole conversation is one example, so most turns would be learned in a form that never
occurs when the model is running. Keeping the block everywhere makes the two identical, and lets the
server reuse its cache from one turn to the next. Used for training and for serving the tuned model.
The untuned model is served with its original template.
"""

CONDITION = "loop.index0 > ns.last_query_index"


def keep_thinking_block(template: str) -> str:
    if template.count(CONDITION) != 1:
        raise ValueError("the template has changed upstream, check it before training")
    return template.replace(CONDITION, "true")
