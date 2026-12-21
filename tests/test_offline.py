import socket

import pytest


def test_local_event_loop_transport():
    with socket.socket() as server, socket.socket() as client:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        client.settimeout(2)
        client.connect(server.getsockname())
        peer, _ = server.accept()
        peer.close()
    with pytest.raises(OSError, match="Çevrimdışı"):
        socket.getaddrinfo("offline.invalid", 443)
