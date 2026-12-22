"""Shared Sim command and checkout protocol for resident clients."""

from time import sleep

from emuvista_agent.http import ServiceHTTPError, request


def public_result(result):
    # Keep instance IDs in the Sim API for renderers and legacy clients.
    if isinstance(result, dict):
        result.pop('item_id', None)
        if isinstance(result.get('seated_on'), dict):
            result['seated_on'].pop('id', None)
    return result


def send_command(game, body):
    try:
        return request(game, '/command', method='POST', body=body, read_error=True)
    except ServiceHTTPError as exc:
        if exc.status == 503 and isinstance(exc.details, dict) and exc.details.get('error'):
            raise RuntimeError(exc.details['error']) from exc
        raise


def quote(game, text, balance):
    body = {'command': text, 'budget_minor': balance['balanceMinor']}
    result = send_command(game, body)
    if isinstance(result, dict) and result.get('checkout_walk_id'):
        # Wait outside the game process. The server checks the walk again before quoting.
        sleep(result['walk']['remaining_seconds'])
        result = send_command(game, {**body, 'checkout_walk_id': result['checkout_walk_id']})
    return result
