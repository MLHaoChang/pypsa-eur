"""The two sides of the crash: a reader that holds the lock, a test's own writer that does not."""
import faulthandler, sys, tempfile, pathlib, threading, time, logging
faulthandler.enable(); logging.disable(50)
from services.pypsa_service import PyPSAService
from tests import netcdf_guard, test_campus_electrical_service as t
netcdf_guard.install()
import pypsa
d = pathlib.Path(tempfile.mkdtemp()); n = t.hub_network(priced=True); n.export_to_netcdf(str(d/"a.nc"))
stop = threading.Event(); reads = 0
def read():
    global reads
    while not stop.is_set():
        with PyPSAService.get_netcdf_io_lock():
            pypsa.Network(str(d/"a.nc")); reads += 1
        time.sleep(0.02)  # so that the writer gets its turn
for _ in range(1): threading.Thread(target=read, daemon=True).start()
end = time.time() + float(sys.argv[1]); writes = 0
while time.time() < end:
    n.export_to_netcdf(str(d/f"w{writes%3}.nc")); writes += 1
stop.set(); time.sleep(1); print("ended normally", "writes", writes, "reads", reads, "noted", len(netcdf_guard.take()))
