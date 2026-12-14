"""Parameter types of a Solidity signature such as ``f(uint256,(address,bytes)[])``.

A leaf module, so that the modules ``core`` imports, ``errors`` among them,
can use it too.
"""


def split_param_types(signature: str) -> list[str]:
    """Split the parameter types of ``signature`` at top-level commas.

    A tuple type stays one entry, nested tuples and tuple arrays included.
    A tuple type such as ``(uint256,address)`` works as ``signature`` too and
    yields its component types.
    """
    if not (params := signature[signature.index("(") + 1 : signature.rindex(")")]):
        return []
    result = []
    depth = 0
    current: list[str] = []
    for char in params:
        if char == "(":
            depth += 1
            current.append(char)
        elif char == ")":
            depth -= 1
            current.append(char)
        elif char == "," and depth == 0:
            result.append("".join(current).strip())
            current = []
        else:
            current.append(char)
    if last := "".join(current).strip():
        result.append(last)
    return result
