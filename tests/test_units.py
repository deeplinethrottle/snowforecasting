from snowforecast.units import add_inches, inches


def test_inches():
    assert inches(None) == "–"
    assert inches(0) == "0"
    assert inches(2) == "0.8"
    assert inches(25) == "10"
    assert inches(30.5) == "12"


def test_add_inches_to_text():
    assert add_inches("About 25 cm on Friday") == "About 25 cm (10 in) on Friday"
    assert add_inches("10–20 cm by Sunday") == "10–20 cm (4–8 in) by Sunday"
    assert add_inches("15 to 30 cm") == "15 to 30 cm (6–12 in)"
    assert add_inches("MOST SNOW 40 CM") == "MOST SNOW 40 CM (16 IN)"
    # already has inches, or no amount: left alone
    assert add_inches("25 cm (10 in) already") == "25 cm (10 in) already"
    assert add_inches("a few cm at most") == "a few cm at most"
    assert add_inches("1,200 m freezing level") == "1,200 m freezing level"
