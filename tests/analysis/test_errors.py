from smelt.analysis.errors import AnalysisError, InvalidOptionError


def test_an_invalid_option_keeps_its_name_and_value_out_of_the_message() -> None:
    error = InvalidOptionError("unknown rule", option="--select", value="typo")

    assert isinstance(error, AnalysisError)
    assert str(error) == "unknown rule"
    assert f"{error.option}={error.value}" == "--select=typo"
