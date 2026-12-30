"""The token and price code of Claude Code transcripts: the token buckets, the weighted token sum, the price factor
and list-price dollars of one API call, and the reading of one call's usage from its assistant entries."""
import re

from ...constants import (LONG_PROMPT_FACTORS, LONG_PROMPT_PRICES, LONG_PROMPT_TOKENS, MODEL_FACTORS, PRICE_PARTS,
                          PRICES)

# Relative price ratios per token kind (input = 1); only the ratios matter here.
# TODO(VK, revisit 2027-02-28): re-check the weights against current list prices — see ADR-0002
WEIGHTS = {'input': 1, 'cache_write': 1.25, 'cache_read': 0.1, 'output': 5}
USAGE_FIELDS = {'input': 'input_tokens', 'cache_write': 'cache_creation_input_tokens',
                'cache_read': 'cache_read_input_tokens', 'output': 'output_tokens'}
# The two cache write kinds inside `usage.cache_creation`, keyed by their PRICE_PARTS name.
SPLIT_FIELDS = {'cache_write_5m': 'ephemeral_5m_input_tokens', 'cache_write_1h': 'ephemeral_1h_input_tokens'}


def new_bucket():
    return dict.fromkeys(USAGE_FIELDS, 0)


def add_bucket(target, source):
    for key in USAGE_FIELDS:
        target[key] += source[key]


def weighted(bucket):
    return round(sum(WEIGHTS[k] * bucket[k] for k in WEIGHTS), 2)


def with_weighted(bucket):
    return {**bucket, 'weighted': weighted(bucket)}


def bucket_for(table, key):
    return table.setdefault(key, new_bucket())


def model_factor(model, tokens):
    """The price factor of one API call (MODEL_FACTORS, with the long-prompt tier of LONG_PROMPT_FACTORS),
    from the family word in `model` and the call's `tokens` bucket; None for a model with no factor."""
    family = next((name for name in MODEL_FACTORS if name in model.lower()), None)
    if family is None:
        return None
    if long_prompt(tokens):
        return LONG_PROMPT_FACTORS.get(family, MODEL_FACTORS[family])
    return MODEL_FACTORS[family]


def long_prompt(tokens):
    """True when the prompt of a call's `tokens` bucket (input + cache writes + cache reads) is over
    LONG_PROMPT_TOKENS."""
    return tokens['input'] + tokens['cache_write'] + tokens['cache_read'] > LONG_PROMPT_TOKENS


def call_dollars(model, tokens, split):
    """The list-price dollars of one API call per PRICE_PARTS name, from the PRICES row whose key is in
    `model` (LONG_PROMPT_PRICES over LONG_PROMPT_TOKENS of prompt); None for a model with no row. With no
    `split` of the cache writes, all of them are priced at the 5-minute rate."""
    row = next((key for key in PRICES if re.search(rf'(?<![a-z]){key}(?!\d)', model.lower())), None)
    if row is None:
        return None
    rates = LONG_PROMPT_PRICES.get(row, PRICES[row]) if long_prompt(tokens) else PRICES[row]
    split = split or {'cache_write_5m': tokens['cache_write'], 'cache_write_1h': 0}
    counts = {'input': tokens['input'], **split, 'cache_read': tokens['cache_read'], 'output': tokens['output']}
    return {part: counts[part] * rate / 1_000_000 for part, rate in zip(PRICE_PARTS, rates, strict=True)}


def read_call(entry, message, calls):
    """Add the usage of an assistant entry to `calls`, keyed by the message id, else the entry uuid (each
    only as a non-empty string), else the identity of the entry object. Returns True when the entry is
    skipped for a missing `model` (or one that is not a string) or `usage`; a `<synthetic>` entry is
    skipped without being counted."""
    usage = message.get('usage')
    model = message.get('model')
    if model == '<synthetic>':
        return False
    if not isinstance(usage, dict) or not model or not isinstance(model, str):
        return True
    key = next((v for v in (message.get('id'), entry.get('uuid')) if isinstance(v, str) and v), id(entry))
    call = calls.setdefault(key, {'model': model, 'tokens': new_bucket(), 'skill': None, 'agent': None,
                                  'split': None})
    for field, source in USAGE_FIELDS.items():
        value = usage.get(source)
        if isinstance(value, int):
            call['tokens'][field] = max(call['tokens'][field], value)
    creation = usage.get('cache_creation')
    creation = creation if isinstance(creation, dict) else {}
    found = {field: creation[source] for field, source in SPLIT_FIELDS.items()
             if isinstance(creation.get(source), int)}
    if found:
        split = call['split'] = call['split'] or dict.fromkeys(SPLIT_FIELDS, 0)
        for field, value in found.items():
            split[field] = max(split[field], value)
    call['skill'] = call['skill'] or entry.get('attributionSkill')
    call['agent'] = call['agent'] or entry.get('attributionAgent')
    return False
