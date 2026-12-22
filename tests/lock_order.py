"""The lock order of the server: the team library first, then the board (#416), then the HockeyOnline offers (#431). Saving a
team holds the library, goes for the board and reads the offers for the state it answers with; a new game goes for the offers
with the board locked. So a thread that holds one of them and asks for an earlier one can hang the server and the engine loop
for good.

``install`` (conftest.py, once) puts an ``OrderedLock`` in the place of each of these locks: whoever asks for one while the
same thread holds a later one, and does not hold the lock itself already, is written down. The ``team_lock_order`` fixture
(conftest.py) fails the test then, whether or not the other thread was there at that moment. Tests may set ``before`` of a
lock: it is called when a thread is about to wait for it, which drives two threads step by step."""
import threading
import traceback
import weakref

ORDER = ("team library", "board", "offers")
_owners: dict[str, tuple[weakref.ref, ...]] = dict.fromkeys(ORDER, ())    # every object with such a lock in this process;
_owners_mu = threading.Lock()                                             # replaced as a whole, so reading needs no lock
found: list[str] = []                    # the violations since the fixture looked last


def held(rank: int) -> bool:
    """This thread holds a lock of this rank. A test may have put another lock in its place: that one is not asked."""
    for ref in _owners[ORDER[rank]]:
        lock = getattr(ref(), _NAMES[rank], None)
        owned = getattr(lock, "_is_owned", None)
        if owned is not None and owned():
            return True
    return False


class OrderedLock:
    """The RLock itself, with a look at the order before it is taken."""

    def __init__(self, real, rank: int):
        self.real, self.rank, self.before = real, rank, None

    def acquire(self, *a, **k) -> bool:
        if not self.real._is_owned():
            later = [ORDER[r] for r in range(self.rank + 1, len(ORDER)) if held(r)]
            if later:
                stack = [f"{f.filename.rsplit('/', 1)[-1]}:{f.lineno} {f.name}" for f in traceback.extract_stack()
                         if "/stadionuhr/" in f.filename and "/tests/" not in f.filename]
                found.append(f"{threading.current_thread().name}: {ORDER[self.rank]} with the {' and the '.join(later)} "
                             "locked: " + " < ".join(reversed(stack[-12:])))
            if self.before is not None:
                self.before()
        return self.real.acquire(*a, **k)

    def release(self) -> None:
        self.real.release()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *_exc) -> None:
        self.release()

    def _is_owned(self) -> bool:
        return self.real._is_owned()


class _Attribute:
    """The lock attribute of a class, stored in the instance as before, as an ``OrderedLock`` when it is an RLock."""

    def __init__(self, name: str, rank: int):
        self.name, self.rank = name, rank

    def __get__(self, obj, _cls=None):
        if obj is None:
            return self
        try:
            return vars(obj)[self.name]
        except KeyError:
            raise AttributeError(self.name) from None

    def __set__(self, obj, lock) -> None:
        kind = ORDER[self.rank]
        with _owners_mu:
            _owners[kind] = (*(r for r in _owners[kind] if r() is not None and r() is not obj), weakref.ref(obj))
        if hasattr(lock, "_is_owned") and not isinstance(lock, OrderedLock):
            lock = OrderedLock(lock, self.rank)
        vars(obj)[self.name] = lock

    def __delete__(self, obj) -> None:
        del vars(obj)[self.name]


_NAMES = ("_lock", "lock", "mu")         # the attribute of each lock, in the order of ORDER


def install() -> None:
    from stadionuhr.horelay.offer import OfferShared
    from stadionuhr.state import Scoreboard
    from stadionuhr.teams import TeamLibrary
    for rank, cls in enumerate((TeamLibrary, Scoreboard, OfferShared)):
        setattr(cls, _NAMES[rank], _Attribute(_NAMES[rank], rank))
