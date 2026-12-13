"""ELB for Envoy standalone lab: create, test, update, break, delete.

Prints one JSON line per event. Requires the lab-network stack outputs.
Always tries to delete the proxy on the way out.

    python lab.py elb-envoy-lab
"""

import json
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone

import boto3
from botocore.exceptions import ClientError

REGION = "us-east-1"
STACK = sys.argv[1] if len(sys.argv) > 1 else "elb-envoy-lab"
NAME = "blog-elb-envoy-lab"

cfn = boto3.client("cloudformation", region_name=REGION)
elb = boto3.client("elb-proxy", region_name=REGION)
logs = boto3.client("logs", region_name=REGION)
T0 = time.time()


def log(event, **kw):
    print(json.dumps({"t": round(time.time() - T0, 1), "event": event, **kw}, default=str), flush=True)


def err(e):
    return {"code": e.response["Error"]["Code"], "message": e.response["Error"].get("Message")}


def read(path):
    with open(path, "rb") as f:
        return f.read()


def curl(url, *headers):
    args = ["curl", "-s", "-m", "5", "-o", "-", "-w", "\n%{http_code} %{remote_ip}", url]
    for h in headers:
        args += ["-H", h]
    out = subprocess.run(args, capture_output=True, text=True).stdout
    body, _, tail = out.rpartition("\n")
    code, _, ip = tail.partition(" ")
    return {"status": code, "ip": ip, "body": body.strip()}


def curl_headers(url):
    return subprocess.run(["curl", "-s", "-m", "5", "-D", "-", "-o", "/dev/null", url],
                          capture_output=True, text=True).stdout.strip().splitlines()


out = {o["OutputKey"]: o["OutputValue"] for o in cfn.describe_stacks(StackName=STACK)["Stacks"][0]["Outputs"]}
network = {
    "ipConfiguration": {"ipAddressingConfiguration": {"ipv4Addressability": "internet-facing", "ipv6Addressability": "off"}},
    "vpcConfiguration": {
        "subnets": [{"subnetId": out["SubnetA"]}, {"subnetId": out["SubnetB"]}],
        "securityGroups": [{"securityGroupId": out["SecurityGroup"]}],
    },
}


def create(config_path, name):
    return elb.create_proxy(
        name=name, type="envoy", proxyVersion="1.40", roleArn=out["RoleArn"],
        configuration={"configurationFile": {"configurationBytes": read(config_path)}},
        networkConfiguration=network, tags={"purpose": "blog-lab"},
    )


log("versions", items=elb.list_proxy_versions(type="envoy")["items"])

try:
    create("bad-unknown-field.yaml", NAME + "-bad")
    log("bad_unknown_field", result="ACCEPTED (unexpected)")
except ClientError as e:
    log("bad_unknown_field", **err(e))

arn = None
try:
    t = time.time()
    resp = create("config-v1.yaml", NAME)
    arn = resp.get("arn")
    log("create_called", arn=arn, dns=resp.get("dnsName"), status=resp.get("status"))
    last = None
    while True:
        p = elb.get_proxy(proxyIdentifier=arn)
        code = p["status"]["code"]
        if code != last:
            log("state", code=code, reasons=p["status"].get("reasons"), after_s=round(time.time() - t))
            last = code
        if code in ("active", "create-failed", "action-required"):
            break
        if time.time() - t > 45 * 60:
            log("timeout_waiting_active")
            break
        time.sleep(15)
    p.pop("ResponseMetadata", None)
    log("proxy", proxy=p)
    if last != "active":
        raise SystemExit("proxy not active")

    dns = p["dnsName"]
    t = time.time()
    while True:
        try:
            ips = sorted({a[4][0] for a in socket.getaddrinfo(dns, 80, socket.AF_INET)})
            break
        except socket.gaierror:
            time.sleep(10)
    log("dns", name=dns, ips=ips, after_s=round(time.time() - t))
    base = f"http://{dns}"
    time.sleep(5)

    log("curl_root_headers", lines=curl_headers(base + "/"))
    log("curl_api_nokey", **curl(base + "/api"))
    log("curl_api_key", **curl(base + "/api", "x-api-key: demo"))
    time.sleep(65)
    burst = [curl(base + "/") for _ in range(30)]
    log("burst_30", counts={s: sum(1 for b in burst if b["status"] == s) for s in {b["status"] for b in burst}},
        by_ip={ip: [b["status"] for b in burst if b["ip"] == ip] for ip in {b["ip"] for b in burst}})
    time.sleep(65)

    stop = threading.Event()
    samples = []

    def poll():
        while not stop.is_set():
            r = curl(base + "/")
            samples.append({"t": round(time.time() - T0, 1), **r})
            time.sleep(1)

    th = threading.Thread(target=poll)
    th.start()
    time.sleep(5)
    t = time.time()
    u = elb.update_proxy_configuration(proxyIdentifier=arn, configurationFile={"configurationBytes": read("config-v2.yaml")})
    uid = u.get("updateId")
    log("update_v2_called", update_id=uid)
    last = None
    while True:
        st = elb.get_proxy_update(proxyIdentifier=arn, updateIdentifier=uid)["state"]
        key = (st["validationStatus"], st["propagationStatus"])
        if key != last:
            log("update_v2_state", **st, after_s=round(time.time() - t))
            last = key
        if st["propagationStatus"] in ("complete", "failed", "cancelled", "skipped"):
            break
        time.sleep(5)
    time.sleep(15)
    stop.set()
    th.join()
    versions = [("v2" if "v2" in s["body"] else "v1" if "v1" in s["body"] else "other") for s in samples]
    first_v2 = next((s["t"] for s, v in zip(samples, versions) if v == "v2"), None)
    log("update_v2_traffic", samples=len(samples),
        non_200=[s for s in samples if s["status"] not in ("200", "429")],
        status_counts={c: sum(1 for s in samples if s["status"] == c) for c in {s["status"] for s in samples}},
        first_v2_at=first_v2, v1_after_first_v2=sum(1 for s, v in zip(samples, versions) if first_v2 and s["t"] > first_v2 and v == "v1"))

    t = time.time()
    try:
        u = elb.update_proxy_configuration(proxyIdentifier=arn, configurationFile={"configurationBytes": read("bad-file-logger.yaml")})
        uid = u.get("updateId")
        log("bad_file_logger_called", update_id=uid)
        last = None
        while True:
            st = elb.get_proxy_update(proxyIdentifier=arn, updateIdentifier=uid)["state"]
            key = (st["validationStatus"], st["propagationStatus"])
            if key != last:
                log("bad_file_logger_state", **st, after_s=round(time.time() - t))
                last = key
            if st["propagationStatus"] in ("complete", "failed", "cancelled", "skipped"):
                break
            if time.time() - t > 20 * 60:
                log("bad_file_logger_timeout")
                break
            time.sleep(5)
    except ClientError as e:
        log("bad_file_logger_rejected_sync", **err(e))
    log("after_bad_update", **curl(base + "/"))
    log("updates", items=elb.list_proxy_updates(proxyIdentifier=arn)["items"])
    log("log_groups", groups=[g["logGroupName"] for g in logs.describe_log_groups(logGroupNamePrefix="/aws/elb-proxy/")["logGroups"]])
finally:
    if arn:
        t = time.time()
        try:
            elb.delete_proxy(proxyIdentifier=arn)
            log("delete_called")
            while True:
                try:
                    code = elb.get_proxy(proxyIdentifier=arn)["status"]["code"]
                except ClientError as e:
                    if e.response["Error"]["Code"] == "ResourceNotFoundException":
                        code = "gone"
                    else:
                        raise
                if code in ("gone", "deleted"):
                    log("deleted", after_s=round(time.time() - t), final=code)
                    break
                time.sleep(15)
        except ClientError as e:
            log("delete_error", **err(e))
