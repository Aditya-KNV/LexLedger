from retrieval_service.main import LruCache
from retrieval_service.search import fuse


def test_item_found_by_both_searches_ranks_first():
    assert [item for item, _ in fuse([1, 2], [3, 2])][0] == 2


def test_fusion_is_deterministic_on_ties():
    assert [item for item, _ in fuse([5], [4])] == [4, 5]


def test_lru_evicts_least_recently_used():
    cache = LruCache(2)
    cache.put("a", 1)
    cache.put("b", 2)
    assert cache.get("a") == 1
    cache.put("c", 3)
    assert cache.get("b") is None
    assert (cache.get("a"), cache.get("c")) == (1, 3)
