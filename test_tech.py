import os

from git import Actor
from git.repo import Repo

from tech import tech_map


def test_ihp_pdk_version_of_a_git_checkout(tmp_path):
    os.makedirs(tmp_path / "ihp-sg13cmos5l")
    actor = Actor("PDK", "pdk@example.com")
    commit = Repo.init(tmp_path).index.commit("PDK", author=actor, committer=actor)
    assert tech_map["ihp-sg13cmos5l"].read_pdk_version(str(tmp_path)) == {
        "source": "IHP-Open-PDK",
        "version": commit.hexsha,
    }
