import coverage, os, pytest
REPO=os.environ['CC_REPO']
cov=coverage.Coverage(data_file=os.environ['CC_OUT'],include=[REPO+'/pypsa-gui/backend/services/*',REPO+'/pypsa-gui/backend/harness/*',REPO+'/gridspine/*'],config_file=False)
cov.start()
@pytest.hookimpl(hookwrapper=True,tryfirst=True)
def pytest_runtest_protocol(item,nextitem):
    cov.switch_context(item.nodeid); yield; cov.switch_context('~outside')
def pytest_unconfigure(config):
    cov.stop(); cov.save()
