#!/usr/bin/env python3
"""Trivy images, rendered IaC and tracked source; only sanitized findings are persisted."""
import argparse
from collections import Counter
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"test-results"/"trivy"

def command(args, **kwargs):
    return subprocess.run(args, cwd=ROOT, check=True, **kwargs)

def result(path):
    doc=json.loads(path.read_text())
    if not isinstance(doc,dict) or not isinstance(doc.get("SchemaVersion"),int):
        raise ValueError("Invalid Trivy JSON report")
    return doc.get("Results") or []

def summarize(report, kind, scope):
    findings=[]
    field={"image":"Vulnerabilities","config":"Misconfigurations","secret":"Secrets"}[kind]
    for target in report:
        for finding in target.get(field) or []:
            if kind=="config" and finding.get("Status") not in (None,"FAIL"):
                continue
            entry={"scope":scope,"kind":kind,"severity":finding.get("Severity","UNKNOWN"),
                   "target":str(target.get("Target","")).split("/")[-1]}
            if kind=="image":
                entry.update(id=finding.get("VulnerabilityID"),package=finding.get("PkgName"),
                             installed=finding.get("InstalledVersion"),fixed=finding.get("FixedVersion") or "")
            elif kind=="config":
                cause=finding.get("CauseMetadata") or {}
                entry.update(id=finding.get("ID"),title=finding.get("Title"),
                             resource=cause.get("Resource"),start_line=cause.get("StartLine"))
            else:
                # Do not include Match, Code, or any secret value.
                entry.update(id=finding.get("RuleID"),start_line=finding.get("StartLine"))
            findings.append(entry)
    return findings

def violations(findings):
    return [f for f in findings if f["kind"]=="secret"
            or (f["kind"]=="image" and f["severity"]=="CRITICAL" and f.get("fixed"))
            or (f["kind"]=="config" and f["severity"] in {"HIGH","CRITICAL"})]

def policy_test():
    clean=[{"kind":"image","severity":"HIGH","fixed":"1.2"}]
    critical={"kind":"image","severity":"CRITICAL","fixed":"1.2"}
    config={"kind":"config","severity":"HIGH"}
    secret={"kind":"secret","severity":"LOW"}
    assert not violations(clean)
    assert violations(clean+[critical,config,secret])==[critical,config,secret]
    print("PASS: policy regression rejects fixable CRITICAL CVEs, HIGH/CRITICAL misconfigurations and any detected secret",flush=True)

def scan(args, path):
    command(["trivy",*args,"--format","json","--output",str(path),"--exit-code","0"], timeout=600)
    return result(path)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--enforce",action="store_true",help="Return nonzero if any configured security policy fails")
    parser.add_argument("--policy-test",action="store_true",help="Test the gate without installing Trivy")
    args=parser.parse_args()
    policy_test()
    if args.policy_test:
        return
    for tool in ("docker","helm","git","trivy"):
        if not shutil.which(tool):
            raise SystemExit("Missing command: "+tool)
    revision=command(["git","rev-parse","HEAD"],capture_output=True,text=True).stdout.strip()
    short=revision[:12]
    images=[f"bankflow-api:gitops-{short}",f"bankflow-ui:gitops-{short}"]
    findings=[]
    completed=[]
    OUT.mkdir(parents=True,exist_ok=True)
    def save_report():
        counts=Counter(f"{f['kind']}:{f['severity']}" for f in findings)
        blocked=violations(findings)
        complete=len(completed)==4
        policy="INCOMPLETE" if not complete else ("FAIL" if blocked else "PASS")
        report={"revision":revision,"scanned_images":images,"completed_scans":completed,
                "scan_complete":complete,"configuration_scan":"rendered chart, telemetry manifests and Dockerfiles",
                "tracked_source_secret_scan":"tracked-source" in completed,
                "counts":dict(sorted(counts.items())),"policy_passed":None if not complete else not blocked,
                "policy_violation_count":len(blocked),"findings":findings}
        (OUT/"report.json").write_text(json.dumps(report,indent=2)+"\n")
        lines=["# BankFlow Trivy security report","",f"Commit: {revision}","",f"Policy result: **{policy}**",
               f"Completed scans: {len(completed)}/4",f"Policy violations so far: {len(blocked)}","",
               "| Finding class | Count |","|---|---:|"]
        lines.extend(f"| {key} | {count} |" for key,count in sorted(counts.items()))
        if not counts:
            lines.append("| No findings in completed scans/severities | 0 |")
        lines.extend(["","See report.json for individual findings (secret values are never included).",
                      "Image scan covers HIGH/CRITICAL vulnerabilities; config scan covers HIGH/CRITICAL misconfigurations.",
                      "Policy blocks fixable CRITICAL vulnerabilities, HIGH/CRITICAL config findings, and any detected secret.",
                      "Audit mode reports vulnerability/config failures without pretending the security gate passed."])
        (OUT/"summary.md").write_text("\n".join(lines)+"\n")
        return counts,blocked
    save_report()
    with tempfile.TemporaryDirectory(prefix="bankflow-trivy-") as directory:
        tmp=Path(directory)
        source=tmp/"source"
        source.mkdir()
        archive=tmp/"source.tar"
        # Tracked snapshot only: never scan ignored .env, Vault operator files, TLS keys, or kubeconfig.
        command(["git","archive","--format=tar","-o",str(archive),"HEAD"])
        command(["tar","-xf",str(archive),"-C",str(source)])
        iac=tmp/"iac"
        iac.mkdir()
        with (iac/"bankflow-rendered.yaml").open("w") as f:
            command(["helm","template","bankflow",str(source/"deploy/helm/bankflow"),"--namespace","bankflow-lab",
                     "-f",str(source/"deploy/helm/bankflow/values-gitops.yaml")],stdout=f)
        for name in ("collector.yaml","jaeger.yaml"):
            shutil.copy(source/"deploy/observability"/name,iac/name)
        for name,dockerfile in (("api","backend/Dockerfile.otel"),("ui","frontend/Dockerfile")):
            (iac/name).mkdir()
            shutil.copy(source/dockerfile,iac/name/"Dockerfile")
        for index,image in enumerate(images):
            command(["docker","image","inspect",image],stdout=subprocess.DEVNULL)
            findings+=summarize(scan(["image","--image-src","docker","--scanners","vuln",
                                     "--severity","HIGH,CRITICAL",image],tmp/f"image-{index}.json"),"image",image)
            completed.append(image)
            save_report()
        findings+=summarize(scan(["config","--severity","HIGH,CRITICAL",str(iac)],tmp/"config.json"),"config","rendered-kubernetes-and-dockerfiles")
        completed.append("rendered-iac")
        save_report()
        # The source phase is secret-only. Do not resolve remote Maven packages:
        # the actual Java dependency vulnerabilities are scanned in the built image.
        findings+=summarize(scan(["fs","--scanners","secret","--offline-scan",str(source)],tmp/"secret.json"),"secret","tracked-source")
        completed.append("tracked-source")
    counts,blocked=save_report()
    print("PASS: Trivy completed both image scans, rendered IaC scan and tracked-source secret scan",flush=True)
    print("Trivy finding counts:",dict(counts),flush=True)
    print(f"Security policy: {'PASS' if not blocked else 'FAIL'} ({len(blocked)} violations); report test-results/trivy/report.json",flush=True)
    if any(f["kind"]=="secret" for f in blocked) or (args.enforce and blocked):
        raise SystemExit(1)

if __name__=="__main__":
    main()
