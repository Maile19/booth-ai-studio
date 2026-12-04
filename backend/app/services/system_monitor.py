import os
import time

def get_system_metrics():
    # CPU usage (simple)
    cpu_load = os.getloadavg()
    
    # Memory usage
    with open('/proc/meminfo', 'r') as f:
        meminfo = f.readlines()
    
    mem_total = 0
    mem_free = 0
    for line in meminfo:
        if line.startswith('MemTotal:'):
            mem_total = int(line.split()[1])
        if line.startswith('MemAvailable:'):
            mem_free = int(line.split()[1])
    
    mem_used = mem_total - mem_free
    mem_percent = (mem_used / mem_total) * 100 if mem_total > 0 else 0
    
    # Disk usage
    st = os.statvfs('/')
    disk_total = st.f_blocks * st.f_frsize
    disk_free = st.f_bfree * st.f_frsize
    disk_used = disk_total - disk_free
    disk_percent = (disk_used / disk_total) * 100
    
    # Uptime
    with open('/proc/uptime', 'r') as f:
        uptime = float(f.readline().split()[0])
        
    return {
        "cpu_load_1min": cpu_load[0],
        "mem_percent": round(mem_percent, 2),
        "disk_percent": round(disk_percent, 2),
        "uptime_seconds": int(uptime)
    }
