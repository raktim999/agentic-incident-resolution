# High CPU Utilisation Runbook

**Metric:** `CPUUtilization`  
**Namespace:** `AWS/EC2`, `CWAgent`  
**Severity Triggers:** P2 (>85%), P1 (>95% sustained)

---

## Symptoms

- CloudWatch alarm `CPUUtilization > threshold` in ALARM state
- Application latency increasing proportionally
- Possible OOM errors if CPU contention starves GC threads

---

## Immediate Triage

### Step 1 — Identify the affected instance

```bash
aws cloudwatch describe-alarms \
  --alarm-names "<ALARM_NAME>" \
  --query "MetricAlarms[*].Dimensions"
```

### Step 2 — Check top processes

```bash
ssh ec2-user@<INSTANCE_IP>
top -b -n1 | head -20
ps aux --sort=-%cpu | head -10
```

### Step 3 — Check for runaway threads

```bash
# Java service: check thread dump
kill -3 <PID>          # sends SIGQUIT → thread dump to stdout
jstack <PID> | grep -c "RUNNABLE"
```

---

## Resolution Steps

### Option A — Scale horizontally (preferred for stateless services)

```bash
# Increase Auto Scaling Group desired capacity
aws autoscaling set-desired-capacity \
  --auto-scaling-group-name "<ASG_NAME>" \
  --desired-capacity <CURRENT + 2>
```

### Option B — Kill runaway process

```bash
# Identify PID consuming >50% CPU
TOP_PID=$(ps aux --sort=-%cpu | awk 'NR==2{print $2}')
# Graceful restart
kill -TERM $TOP_PID
# Wait 30s, then force if still running
sleep 30 && kill -KILL $TOP_PID 2>/dev/null
```

### Option C — Restart the application service

```bash
sudo systemctl restart <SERVICE_NAME>
sudo systemctl status <SERVICE_NAME>
```

---

## Verification

```bash
# Confirm CPU returning to normal (wait ~2 min)
aws cloudwatch get-metric-statistics \
  --namespace AWS/EC2 \
  --metric-name CPUUtilization \
  --dimensions Name=InstanceId,Value=<INSTANCE_ID> \
  --start-time $(date -u -d '5 minutes ago' +%Y-%m-%dT%H:%M:%S) \
  --end-time $(date -u +%Y-%m-%dT%H:%M:%S) \
  --period 60 \
  --statistics Average
```

---

## Escalation

Escalate to on-call platform engineer if:
- CPU does not drop below 70% within 10 minutes after remediation
- Multiple instances affected simultaneously (potential DDoS or load balancer issue)
- Service fails to restart
