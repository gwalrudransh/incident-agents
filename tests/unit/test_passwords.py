from incident_system.auth.passwords import hash_password, verify_password


def test_hash_is_salted_and_not_the_password() -> None:
    a, b = hash_password("correct horse"), hash_password("correct horse")
    assert a != b and "correct horse" not in a


def test_verify_accepts_right_and_rejects_wrong_password() -> None:
    h = hash_password("correct horse")
    assert verify_password("correct horse", h)
    assert not verify_password("Correct horse", h)


def test_verify_rejects_garbage_hashes_without_raising() -> None:
    for bad in ("", "plaintext", "scrypt$x$y", "scrypt$16384$8$1$!!$!!"):
        assert not verify_password("anything", bad)
