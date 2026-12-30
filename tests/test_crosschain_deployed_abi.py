"""The SDK's crosschain surface against the ABI of both deployed sets, recorded
in ``fixtures/crosschain_abi.json`` by ``scripts/record_crosschain_abi.py``.

The record is the contracts source of each set. Its function selectors were
also found in the deployed bytecode of the CCIP factories, executors,
dispatchers and libraries, of both Stargate factories and of the whitelisted
fuses. No Stargate executor or dispatcher is deployed.
"""

from __future__ import annotations

import inspect
import json
import warnings
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from eth_utils import function_signature_to_4byte_selector

from ipor_fusion.core.contract import ContractWrapper
from ipor_fusion.crosschain import (
    CcipCrosschainFactory,
    CcipRouteConfig,
    CrosschainFactoryAbi,
    ExecutorInitParams,
    SafetyConfig,
    StargateCrosschainFactory,
    fuses,
)
from ipor_fusion.crosschain import contracts as shared
from ipor_fusion.crosschain.ccip import contracts as ccip
from ipor_fusion.crosschain.ccip.events import CCIP_EVENTS
from ipor_fusion.crosschain.errors import CROSSCHAIN_ERROR_SIGNATURES
from ipor_fusion.crosschain.stargate import contracts as stargate

SETS = json.loads((Path(__file__).parent / "fixtures/crosschain_abi.json").read_text())
ADDRESS = "0x" + "11" * 20
#: Chainlink's and LayerZero's contracts are not part of either set.
THIRD_PARTY = {"StargateTokenMessaging"}
#: Errors of the Plasma Vault and LayerZero libraries the contracts compile in,
#: which the crosschain registry leaves to their own modules.
NOT_REGISTERED = {
    "ArrayLengthMismatch()",
    "AssetPriceSourceAlreadySet()",
    "BalanceFuseAlreadyExists(uint256,address)",
    "BalanceFuseDoesNotExist(uint256,address)",
    "BalanceFuseMarketIdMismatch(uint256,address)",
    "BalanceFuseNotReadyToRemove(uint256,address,uint256)",
    "DVN_InvalidDVNIdx()",
    "DVN_InvalidDVNOptions(uint256)",
    "DeploymentFailed()",
    "EmptyArrayNotSupported()",
    "Executor_InvalidLzComposeOption()",
    "Executor_InvalidLzReceiveOption()",
    "Executor_InvalidNativeDropOption()",
    "FuseAlreadyExists()",
    "FuseDoesNotExist()",
    "FuseUnsupported(address)",
    "InstantWithdrawalFuseEmptyParams(address)",
    "InstantWithdrawalFuseIndexOutOfBounds(uint256,uint256)",
    "InvalidExpectedPrice()",
    "InvalidLocalDecimals()",
    "InvalidManagementFee(uint256)",
    "InvalidPerformanceFee(uint256)",
    "InvalidSize(uint256,uint256)",
    "MathOverflow()",
    "PriceDeltaTooHigh()",
    "SlippageExceeded(uint256,uint256)",
    "UnauthorizedCaller()",
    "UnexpectedPriceResult()",
    "UnsupportedAsset()",
    "UnsupportedPriceOracleMiddleware()",
    "UnsupportedQuoteCurrencyFromOracle()",
    "WrongAddress()",
    "WrongArrayLength()",
    "WrongCaller(address)",
    "WrongDecimals()",
    "WrongValue()",
    "ZeroAddress(string)",
}

_ROUTE = CcipRouteConfig(1, ADDRESS, ADDRESS, 2, 3, 4, True)
#: Arguments of the methods that look at them before encoding.
_ARGUMENTS = {
    "schedule_factory_route": (1, _ROUTE),
    "execute_factory_route": (1, _ROUTE),
    "schedule_dispatcher_deployment_gas_limit": (1, 2),
    "execute_dispatcher_deployment_gas_limit": (1, 2),
    "register_executor_route": (ADDRESS, 1, _ROUTE),
}


def _contract_names(wrapper: str) -> list[str]:
    """The contracts a wrapper class is bound to; the shared bases to both
    transports."""
    if wrapper.startswith(("Ccip", "Stargate")):
        return [wrapper]
    return [f"Ccip{wrapper}", f"Stargate{wrapper}"]


def _sdk_calls(monkeypatch) -> list[tuple[str, str, list[str] | None]]:
    """``(wrapper class, signature, output types)`` of every wrapper method,
    ``create_executor`` aside."""
    recorded: list[tuple[str, list[str] | None]] = []

    def view(_self, signature, *_args, output_types, **_kwargs):
        recorded.append((signature, list(output_types)))

    def write(_self, signature, *_args):
        recorded.append((signature, None))

    monkeypatch.setattr(ContractWrapper, "_view", view)
    monkeypatch.setattr(ContractWrapper, "_write", write)
    calls = []
    for module in (shared, ccip, stargate):
        for name, cls in vars(module).items():
            if (
                not inspect.isclass(cls)
                or not issubclass(cls, ContractWrapper)
                or cls.__module__ != module.__name__
                or name in THIRD_PARTY
            ):
                continue
            for method, function in vars(cls).items():
                if method.startswith("_") or method == "create_executor":
                    continue
                if not inspect.isfunction(function):
                    continue
                parameters = list(inspect.signature(function).parameters.values())[1:]
                arguments = _ARGUMENTS.get(method) or [
                    MagicMock()
                    for p in parameters
                    if p.kind != p.KEYWORD_ONLY and p.default is p.empty
                ]
                before = len(recorded)
                function(cls(ADDRESS), *arguments)
                assert len(recorded) > before, f"{name}.{method} made no call"
                calls += [(name, *call) for call in recorded[before:]]
    return calls


@pytest.mark.parametrize("abi", CrosschainFactoryAbi)
def test_every_wrapper_call_is_in_the_deployed_abi(abi, monkeypatch):
    functions = SETS[abi.name]["functions"]
    wrong = []
    for wrapper, signature, outputs in _sdk_calls(monkeypatch):
        for contract in _contract_names(wrapper):
            deployed = functions[contract]
            if signature not in deployed:
                wrong.append(f"{contract}: no {signature}")
            elif outputs is not None and outputs != deployed[signature]:
                wrong.append(
                    f"{contract}.{signature} returns {deployed[signature]}, "
                    f"the SDK reads {outputs}"
                )
    assert not wrong


def _create_executor_data(abi, anchor_band_bps):
    """The calldata of both factories' ``create_executor``, by contract."""
    ccip_call = CcipCrosschainFactory(ADDRESS, abi=abi).create_executor(
        b"\x01" * 32,
        b"\x02" * 32,
        ADDRESS,
        SafetyConfig(
            ADDRESS, ADDRESS, ADDRESS, ADDRESS, 1, 2, 3, 4, 5, anchor_band_bps
        ),
    )
    stargate_call = StargateCrosschainFactory(ADDRESS, abi=abi).create_executor(
        b"\x01" * 32,
        ExecutorInitParams(
            b"\x02" * 32,
            ADDRESS,
            ADDRESS,
            ADDRESS,
            1,
            ADDRESS,
            ADDRESS,
            2,
            3,
            4,
            5,
            6,
            anchor_band_bps,
        ),
    )
    return {
        "CcipCrosschainFactory": ccip_call.data,
        "StargateCrosschainFactory": stargate_call.data,
    }


@pytest.mark.parametrize(
    ("abi", "anchor_band_bps"),
    [(CrosschainFactoryAbi.LEGACY, None), (CrosschainFactoryAbi.ANCHOR_BAND, 2_000)],
)
def test_create_executor_matches_the_factory(abi, anchor_band_bps):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        data = _create_executor_data(abi, anchor_band_bps)
    for contract, calldata in data.items():
        [signature] = [
            s
            for s in SETS[abi.name]["functions"][contract]
            if s.startswith("createExecutor(")
        ]
        assert calldata[:4] == function_signature_to_4byte_selector(signature)
        if anchor_band_bps is not None:
            # The last member of a static struct is the last word.
            assert calldata[-32:] == anchor_band_bps.to_bytes(32, "big")


@pytest.mark.parametrize(
    ("abi", "anchor_band_bps", "message"),
    [
        (CrosschainFactoryAbi.LEGACY, 2_000, "takes no anchor_band_bps"),
        (CrosschainFactoryAbi.ANCHOR_BAND, None, "requires anchor_band_bps"),
    ],
)
def test_a_configuration_of_the_other_revision_is_refused(
    abi, anchor_band_bps, message
):
    with pytest.raises(ValueError, match=message):
        _create_executor_data(abi, anchor_band_bps)


def test_an_omitted_abi_warns_and_encodes_the_legacy_struct():
    with pytest.warns(FutureWarning, match="without abi="):
        omitted = _create_executor_data(None, None)
    assert omitted == _create_executor_data(CrosschainFactoryAbi.LEGACY, None)


@pytest.mark.parametrize(
    ("fuse", "name"),
    [
        (fuses.CcipCrosschainSupplyFuse, "CcipCrosschainSupplyFuse"),
        (fuses.CcipCrosschainCommandFuse, "CcipCrosschainCommandFuse"),
        (fuses.StargateCrosschainSupplyFuse, "StargateCrosschainSupplyFuse"),
        (fuses.StargateCrosschainCommandFuse, "StargateCrosschainCommandFuse"),
        (fuses.CrosschainClaimFuse, "CrosschainClaimFuse"),
    ],
)
@pytest.mark.parametrize("abi", CrosschainFactoryAbi)
def test_every_fuse_signature_is_in_the_deployed_abi(abi, fuse, name):
    signatures = fuse.SIGNATURES
    assert set(signatures) <= set(SETS[abi.name]["functions"][name])


def test_the_event_registry_is_the_newest_set_and_covers_the_legacy_one():
    registered = {spec.signature for spec in CCIP_EVENTS}
    assert registered == set(SETS["ANCHOR_BAND"]["events"])
    assert set(SETS["LEGACY"]["events"]) <= registered


@pytest.mark.parametrize("abi", CrosschainFactoryAbi)
def test_every_contract_error_is_registered(abi):
    missing = set(SETS[abi.name]["errors"]) - set(CROSSCHAIN_ERROR_SIGNATURES)
    assert missing <= NOT_REGISTERED
