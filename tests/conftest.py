"""What every test in this suite is given, whether it asks or not."""
import pytest
from OpenGLContext.contentpacks import vehicles
from OpenGLContext.contentpacks.store import ContentStore

from glisteel import content


@pytest.fixture(autouse=True)
def content_store_is_not_the_real_one(tmp_path_factory, monkeypatch):
    """Keep the suite out of the player's own downloaded content.

    A downloaded track is a track like any other, so `tracks.library` lists
    them beside the ones on disk wherever it is pointed -- which is right for
    a player and wrong for a test, because the answer then depends on what the
    machine running it happens to have fetched. A test that wants downloaded
    tracks builds a store and says so, as `test_content` does.
    """
    root = tmp_path_factory.mktemp('content')
    monkeypatch.setattr(content, 'store',
                        lambda root=str(root): content.ContentStore(
                            content.NAMESPACE, root=root))


@pytest.fixture(autouse=True)
def vehicle_store_is_not_the_real_one(tmp_path_factory, monkeypatch):
    """As above, for the cars of installed vehicle packs: a test that wants some installs them."""
    root = str(tmp_path_factory.mktemp('vehicles'))
    monkeypatch.setattr(vehicles, 'vehicle_store', lambda: ContentStore(vehicles.STORE, root=root))
