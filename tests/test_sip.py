"""Local lab only: challenge REGISTER, call virtual speaker and verify G.711 echo."""
import hashlib
import re
import socket
import struct
import time

from vcam.sip import Endpoint, SipManager, validate

PASSWORD = 'sip-test#test!@123'


def headers(message):
    return {k.lower(): v.strip() for k, v in
            (line.split(":", 1) for line in message.split("\r\n")[1:] if ":" in line)}


def md5(value):
    return hashlib.md5(value.encode()).hexdigest()


def wait_for(predicate, endpoint):
    for _ in range(100):
        value = predicate()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError(endpoint.state())


def response(request, status, extra):
    fields = headers(request)
    via = re.sub(r";rport$", ";received=127.0.0.1;rport=" +
                 fields['via'].split(":")[1].split(";")[0], fields["via"])
    return (f"SIP/2.0 {status}\r\nVia: {via}\r\nFrom: {fields['from']}\r\n"
            f"To: {fields['to']};tag=server\r\nCall-ID: {fields['call-id']}\r\n"
            f"CSeq: {fields['cseq']}\r\nServer: VCamLab\r\n{extra}Content-Length: 0\r\n\r\n").encode()


def register(server, endpoint):
    data, address = server.recvfrom(8192)
    request = data.decode()
    assert request.startswith("REGISTER "), request
    server.sendto(response(request, "401 Unauthorized",
                           'WWW-Authenticate: Digest realm="VCamLab", nonce="local-test-nonce", algorithm=MD5, qop="auth"\r\n'), address)
    data, address = server.recvfrom(8192)
    request = data.decode()
    fields = headers(request)
    auth = dict((k, a or b) for k, a, b in re.findall(
        r'(\w+)=(?:"([^"]*)"|([^, ]+))', fields["authorization"]))
    h1 = md5(f'{auth["username"]}:VCamLab:{PASSWORD}')
    h2 = md5(f'REGISTER:{auth["uri"]}')
    assert auth["response"] == md5(f'{h1}:{auth["nonce"]}:{auth["nc"]}:{auth["cnonce"]}:auth:{h2}')
    server.sendto(response(request, "200 OK", f"Contact: {fields['contact']}\r\nExpires: 120\r\n"), address)
    wait_for(lambda: endpoint.state()["registration"] == "registered", endpoint)
    return address


def receive_final(server, method):
    while True:
        packet, _ = server.recvfrom(16384)
        message = packet.decode()
        if message.startswith("SIP/2.0 200") and headers(message)["cseq"].endswith(method):
            return message


def invite(server, rtp, address, endpoint, mode):
    port = server.getsockname()[1]
    uri = f"sip:201@127.0.0.1:{address[1]}"
    sdp = ("v=0\r\no=lab 1 1 IN IP4 127.0.0.1\r\ns=VCam SIP smoke\r\n"
           f"c=IN IP4 127.0.0.1\r\nt=0 0\r\nm=audio {rtp.getsockname()[1]} RTP/AVP 8\r\n"
           "a=rtpmap:8 PCMA/8000\r\na=sendrecv\r\n")
    call_id = f"{mode}-lab@localhost"

    def send(method, branch, seq, target, to, body=""):
        packet = (f"{method} {target} SIP/2.0\r\nVia: SIP/2.0/UDP 127.0.0.1:{port};branch=z9hG4bK{branch};rport\r\n"
                  f"From: <sip:101@127.0.0.1>;tag=lab\r\nTo: {to}\r\nCall-ID: {call_id}\r\n"
                  f"CSeq: {seq} {method}\r\nMax-Forwards: 70\r\nContact: <sip:101@127.0.0.1:{port}>\r\n"
                  + ("Content-Type: application/sdp\r\n" if body else "")
                  + f"Content-Length: {len(body)}\r\n\r\n{body}")
        server.sendto(packet.encode(), address)

    send("INVITE", "invite", 1, uri, "<sip:201@127.0.0.1>", sdp)
    if mode == "phone":
        wait_for(lambda: endpoint.state()["call"] == "incoming", endpoint)
        endpoint.phone_action("answer", {})
    answer = receive_final(server, "INVITE")
    fields = headers(answer)
    target = re.search(r"<([^>]+)>", fields["contact"]).group(1)
    send("ACK", "ack", 1, target, fields["to"])
    wait_for(lambda: endpoint.state()["call"] == "connected", endpoint)
    if mode == "echo":
        media_port = int(re.search(r"m=audio (\d+)", answer).group(1))
        payload = bytes([0x1A]) * 160
        returned = False
        rtp.settimeout(0.02)
        for seq in range(1, 90):
            packet = struct.pack("!BBHII", 128, 8, seq, seq * 160, 0x2010) + payload
            rtp.sendto(packet, (address[0], media_port))
            try:
                returned |= rtp.recv(2048)[12:] == payload
            except TimeoutError:
                pass
            time.sleep(0.02)
            if returned:
                break
        assert returned, "No matching G.711 payload echoed"
    elif mode == "paging":
        assert "a=recvonly" in answer, answer
    send("BYE", "bye", 2, target, fields["to"])
    receive_final(server, "BYE")
    wait_for(lambda: endpoint.state()["call"] == "idle", endpoint)


def outgoing(server, rtp, endpoint):
    endpoint.phone_action("call", {"number": "101"})
    packet, address = server.recvfrom(16384)
    request = packet.decode()
    assert request.startswith("INVITE sip:101@"), request
    media_port = rtp.getsockname()[1]
    sdp = ("v=0\r\no=lab 1 1 IN IP4 127.0.0.1\r\ns=Lab\r\nc=IN IP4 127.0.0.1\r\nt=0 0\r\n"
           f"m=audio {media_port} RTP/AVP 8\r\na=rtpmap:8 PCMA/8000\r\na=sendrecv\r\n")
    contact = f"Contact: <sip:101@127.0.0.1:{server.getsockname()[1]}>\r\n"
    answer = response(request, "200 OK", contact + "Content-Type: application/sdp\r\n")
    answer = answer.replace(b"Content-Length: 0", f"Content-Length: {len(sdp)}".encode()) + sdp.encode()
    server.sendto(answer, address)
    packet, _ = server.recvfrom(16384)
    assert packet.startswith(b"ACK "), packet
    wait_for(lambda: endpoint.state()["call"] == "connected", endpoint)
    endpoint.phone_action("hangup", {})
    packet, address = server.recvfrom(16384)
    assert packet.startswith(b"BYE "), packet
    server.sendto(response(packet.decode(), "200 OK", ""), address)
    wait_for(lambda: endpoint.state()["call"] == "idle", endpoint)


def run(mode):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as server, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as rtp:
        server.bind(("127.0.0.1", 0))
        rtp.bind(("127.0.0.1", 0))
        server.settimeout(8)
        config = validate("phone" if mode == "phone" else "speaker",
                          dict(host="127.0.0.1", port=server.getsockname()[1],
                          extension="201", enabled=True, password=PASSWORD, mode=mode), {})
        endpoint = Endpoint(SipManager(None).executable, config)
        endpoint.thread.start()
        try:
            address = register(server, endpoint)
            invite(server, rtp, address, endpoint, mode)
            print(f"PASS {mode}: SIP digest REGISTER, INVITE, ACK, media negotiation, BYE")
            if mode == "phone":
                outgoing(server, rtp, endpoint)
                print("PASS phone: manual answer, outbound dial, hangup")
        except BaseException:
            print(endpoint.state())
            raise
        finally:
            endpoint.close()


if __name__ == "__main__":
    run("echo")
    run("paging")
    run("phone")
