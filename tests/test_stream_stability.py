"""Decode an ONVIF profile over TCP, UDP and HTTP while reapplying its configuration.

Run against a test VCam configured with the bundled 25 fps sample:
    python tests/test_stream_stability.py HOST ONVIF_PORT RTSP_PORT USER PASSWORD [SECONDS]
"""

import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from urllib.parse import quote, urlsplit, urlunsplit

from test_raw_soap import PWD, USER, soap


def call(body, service):
    code, response, _ = soap(body, "/onvif/" + service)
    if code != 200:
        raise AssertionError(f"{body}: HTTP {code}: {response}")
    return ET.fromstring(response)


def main():
    seconds = float(sys.argv[6]) if len(sys.argv) > 6 else 80
    result = call("<trt:GetProfiles/>", "media_service")
    profile = next(result.iterfind(".//{*}Profiles"))
    token = profile.attrib["token"]
    encoder = profile.find("{*}VideoEncoderConfiguration").attrib["token"]
    uri = call(
        '<trt:GetStreamUri><trt:StreamSetup><tt:Stream>RTP-Unicast</tt:Stream>'
        '<tt:Transport><tt:Protocol>RTSP</tt:Protocol></tt:Transport></trt:StreamSetup>'
        f'<trt:ProfileToken>{token}</trt:ProfileToken></trt:GetStreamUri>', "media_service"
    ).findtext(".//{*}Uri")
    parts = urlsplit(uri)
    url = urlunsplit(parts._replace(netloc=f"{quote(USER, safe='')}:{quote(PWD, safe='')}@{parts.netloc}"))
    players = {}
    try:
        for transport in ("tcp", "udp", "http"):
            command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-xerror",
                       "-rtsp_transport", transport, "-i", url, "-map", "0:v:0",
                       "-t", str(seconds), "-progress", "pipe:1", "-f", "null", "-"]
            players[transport] = subprocess.Popen(command, stdout=subprocess.PIPE,
                                                   stderr=subprocess.PIPE, text=True)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and all(p.poll() is None for p in players.values()):
            time.sleep(2)
            call(f"<trt:AddVideoEncoderConfiguration><trt:ProfileToken>{token}</trt:ProfileToken>"
                 f"<trt:ConfigurationToken>{encoder}</trt:ConfigurationToken>"
                 "</trt:AddVideoEncoderConfiguration>", "media_service")
            call(f"<tr2:AddConfiguration><tr2:ProfileToken>{token}</tr2:ProfileToken>"
                 f"<tr2:Configuration><tr2:Type>VideoEncoder</tr2:Type><tr2:Token>{encoder}</tr2:Token>"
                 "</tr2:Configuration></tr2:AddConfiguration>", "media2_service")
        for transport, process in players.items():
            out, errors = process.communicate(timeout=seconds + 20)
            progress = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
            frame_count = int(progress.get("frame", "0"))
            media_seconds = int(progress.get("out_time_us", "0")) / 1e6
            assert process.returncode == 0 and frame_count >= seconds * 20 and media_seconds >= seconds - 0.2, (
                transport, process.returncode, media_seconds, frame_count, errors
            )
            print(f"PASS {transport}: {frame_count} decoded frames ({media_seconds:.2f} s)", flush=True)
    finally:
        for process in players.values():
            if process.poll() is None:
                process.kill()
                process.wait()


if __name__ == "__main__":
    main()
