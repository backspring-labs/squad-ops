"""The integration tests' temporary files go into their run's own folder too (#3881): the unit suite's
own test, run where the integration tests' setup is in force."""

from tests.unit.architecture.test_temporary_files_are_the_runs_own import (  # noqa: F401
    test_neither_this_process_nor_a_program_it_starts_writes_to_the_shared_folder,
)


def test_planted_failure_to_prove_the_required_check_reads_a_red_part():
    assert 1 == 2
