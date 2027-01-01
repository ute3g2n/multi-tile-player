import pytest
from PySide6.QtGui import QGuiApplication


@pytest.fixture(scope="session")
def app():
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("QT_QPA_PLATFORM", "offscreen")
        patch.setenv("QT_QUICK_BACKEND", "software")
        application = QGuiApplication([])
        yield application
        application.shutdown()
