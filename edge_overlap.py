"""Opt-in overlap for an existing, verified legacy ingress. No production entry point."""
import hashlib
from cryptography.fernet import InvalidToken
from edge_cutover import VerifiedPair, CutoverBlocked
from private_edge import Gateway, ProtectedOrigin, values


def legacy_binding(request_binding, address):
    return hashlib.sha256(b'legacy-source-v1\0' + request_binding + address).digest()


class MirrorGateway(Gateway):
    def seal(self, scope, tag, request_binding):
        # The old ingress must already convey the exact same source independently.
        # This proof does not add XFF or any plaintext address to the new route.
        raw, = values(scope, b'x-forwarded-for')
        return self.box.encrypt(b'M' + tag + legacy_binding(request_binding, raw))


class TransitionOrigin(ProtectedOrigin):
    def verified_scope(self, scope, data, request_binding):
        legacy = None
        if len(data) == 65 and data[:1] == b'M':
            if not scope.get('client'):
                raise InvalidToken
            legacy = scope['client'][0]
            request_binding = legacy_binding(request_binding, legacy.encode('ascii'))
            data = data[1:]
        sanitized = super().verified_scope(scope, data, request_binding)
        try:
            pair = VerifiedPair(sanitized['client'][0], legacy)
        except CutoverBlocked:
            raise InvalidToken from None
        sanitized['privetek.verified_pair'] = pair
        return sanitized
