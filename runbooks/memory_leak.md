# Memory Leak / High Memory Runbook

**Metric:** `mem_used_percent`, `FreeableMemory`  
**Namespace:** `CWAgent`, `AWS/RDS`  
**Severity Triggers:** P2 (>85%), P1 (>95%)

---

## Symptoms

- `mem_used_percent` rising monotonically over hours/days
- JVM heap approaching Xmx; frequent full GC pauses
- OOM Killer events in `/var/log/messages`

---

## Immediate Triage

### Step 1 — Check memory usage trend

```bash
# On the affected host
free -h
cat /proc/meminfo | grep -E "MemTotal|MemFree|Cached|Buffers"

# Check for OOM events
dmesg | grep -i "oom\|killed process" | tail -20
```

### Step 2 — JVM heap analysis

```bash
# Heap histogram (top memory consumers by class)
jmap -histo:live <PID> | head -30

# Heap dump for offline analysis
jmap -dump:format=b,file=/tmp/heap_$(date +%s).hprof <PID>
aws s3 cp /tmp/heap_*.hprof s3://<DIAGNOSTIC_BUCKET>/heapdumps/
```

---

## Resolution Steps

### Option A — Graceful service restart (fastest mitigation)

```bash
# Drain connections first if behind ALB
aws elbv2 deregister-targets \
  --target-group-arn <TARGET_GROUP_ARN> \
  --targets Id=<INSTANCE_ID>

sleep 30  # drain period

sudo systemctl restart <SERVICE_NAME>

# Re-register after restart
aws elbv2 register-targets \
  --target-group-arn <TARGET_GROUP_ARN> \
  --targets Id=<INSTANCE_ID>
```

### Option B — Increase JVM heap (temporary)

```bash
# Edit service config (systemd)
sudo sed -i 's/-Xmx[0-9]*[mg]/-Xmx8g/g' /etc/systemd/system/<SERVICE>.service
sudo systemctl daemon-reload
sudo systemctl restart <SERVICE_NAME>
```

### Option C — Scale out to distribute load

```bash
aws autoscaling set-desired-capacity \
  --auto-scaling-group-name <ASG_NAME> \
  --desired-capacity <CURRENT + 2>
```

---

## Root Cause Investigation

```bash
# Compare heap snapshots over 10 minutes
# Look for classes with monotonically increasing instance counts
# Common culprits: ThreadLocal, static Maps, event listener leaks

# Check for large retained objects
# Use Eclipse MAT or VisualVM on the uploaded heap dump
```

---

## Escalation

Escalate to engineering lead if:
- OOM events recur within 2 hours of restart
- Heap dump shows a single class retaining >50% of heap
- Issue appears on multiple instances simultaneously (indicates deployment regression)
