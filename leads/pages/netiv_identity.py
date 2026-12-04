MAX_NETIV_ID = 2**63 - 1


class InvalidNetivRecord(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def parse_netiv_id(value, *, required=False):
    if value is None or value == '':
        if required:
            raise InvalidNetivRecord('INVALID_CONVERSATION_ID')
        return None
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise InvalidNetivRecord('INVALID_IDENTIFIER')
    if isinstance(value, str):
        if not value.isascii() or not value.isdecimal() or len(value) > 19:
            raise InvalidNetivRecord('INVALID_IDENTIFIER')
    number = int(value)
    if not 0 < number <= MAX_NETIV_ID:
        raise InvalidNetivRecord('INVALID_IDENTIFIER')
    return number


def optional_contact_id(value):
    try:
        contact_id = parse_netiv_id(value)
    except InvalidNetivRecord:
        return None, 'INVALID_CONTACT_ID'
    return contact_id, '' if contact_id is not None else 'MISSING_CONTACT_ID'
