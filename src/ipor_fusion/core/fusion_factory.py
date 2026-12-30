"""IporFusionFactoryProxy wrapper — deploys a full Fusion vault stack
(plasmaVault + accessManager + 6 managers) in a single tx.

Deployed signature on BASE (verified against the impl bytecode on 2026-05-12,
and on 2026-10-23 for the upgraded impl 0x378fEb2E96082FB965E2BB922AEE484d07c14014):
  clone(string assetName_, string assetSymbol_, address underlyingToken_,
        uint256 redemptionDelayInSeconds_, address owner_,
        uint256 daoFeePackageIndex_) → FusionInstance

Note: the ipor-abi registry has published a 5-arg shape (no
daoFeePackageIndex); both the earlier impl 0x610152a79be7f2aa3aa70520c9331c18fe8d33b7
and the current one expose only the 6-arg variant (selector 0x8697b10a). Always
trust the impl bytecode over the registry when they disagree.

`clone()` is a write — call `.send(ctx)` for a real tx, then decode the
created addresses from its receipt with `factory.decode_clone_receipt(receipt)`,
passing `component_factories=` (`factory.get_factory_addresses()` read at
`receipt["blockHash"]`) to accept each component only from its factory.
An `.call(ctx)` dry run can preview the next CREATE addresses for an atomic
simulation, but a separate transaction can consume them before broadcast.
For external-signer flows, grab the bytes directly:
`factory.clone(...).calldata`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, fields

from eth_abi import decode as abi_decode
from eth_typing import ChecksumAddress
from eth_utils import function_signature_to_4byte_selector, keccak, to_checksum_address

from ipor_fusion.core.contract import Call, ContractWrapper
from ipor_fusion.core.rpc_types import RpcReceipt
from ipor_fusion.onchain_text import sanitize_onchain_text
from ipor_fusion.types import (
    AccessManagerAddress,
    Decimals,
    Period,
    PlasmaVaultAddress,
    parse_access_manager_address,
    parse_checksum_address,
    parse_plasma_vault_address,
)


@dataclass(slots=True, frozen=True)
class CloneArgs:
    """Decoded `FusionFactory.clone(...)` calldata. Mirrors the on-chain
    parameter list 1:1 — useful for off-context flows that inspect a pending
    tx's data (e.g. operator notifications, multisig review UIs)."""

    asset_name: str
    asset_symbol: str
    underlying_token: ChecksumAddress
    redemption_delay_seconds: Period
    owner: ChecksumAddress
    dao_fee_package_index: int


@dataclass(slots=True, frozen=True)
class FusionInstance:
    """17-field tuple returned by FusionFactory.clone()."""

    index: int
    version: int
    asset_name: str
    asset_symbol: str
    asset_decimals: Decimals
    underlying_token: ChecksumAddress
    underlying_token_symbol: str
    underlying_token_decimals: Decimals
    initial_owner: ChecksumAddress
    plasma_vault: PlasmaVaultAddress
    plasma_vault_base: ChecksumAddress
    access_manager: AccessManagerAddress
    fee_manager: ChecksumAddress
    rewards_manager: ChecksumAddress
    withdraw_manager: ChecksumAddress
    context_manager: ChecksumAddress
    price_manager: ChecksumAddress

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> FusionInstance:
        """Rebuild an instance from its JSON form (``dataclasses.asdict``),
        parsing every field: role addresses through their parsers, the rest
        through `parse_checksum_address`, integers and strings type-checked.
        Raises ``ValueError`` on a missing, extra or malformed field."""
        names = {f.name for f in fields(cls)}
        missing = names - data.keys()
        extra = data.keys() - names
        if missing or extra:
            raise ValueError(
                f"FusionInstance fields: missing {sorted(missing)}, extra {sorted(extra)}"
            )
        return cls(
            index=_integer(data["index"]),
            version=_integer(data["version"]),
            asset_name=_text(data["asset_name"]),
            asset_symbol=_text(data["asset_symbol"]),
            asset_decimals=Decimals(_integer(data["asset_decimals"])),
            underlying_token=_address(data["underlying_token"]),
            underlying_token_symbol=_text(data["underlying_token_symbol"]),
            underlying_token_decimals=Decimals(
                _integer(data["underlying_token_decimals"])
            ),
            initial_owner=_address(data["initial_owner"]),
            plasma_vault=parse_plasma_vault_address(_text(data["plasma_vault"])),
            plasma_vault_base=_address(data["plasma_vault_base"]),
            access_manager=parse_access_manager_address(_text(data["access_manager"])),
            fee_manager=_address(data["fee_manager"]),
            rewards_manager=_address(data["rewards_manager"]),
            withdraw_manager=_address(data["withdraw_manager"]),
            context_manager=_address(data["context_manager"]),
            price_manager=_address(data["price_manager"]),
        )


@dataclass(slots=True, frozen=True)
class FactoryAddresses:
    """The seven factories that deploy the contracts of a FusionFactory clone,
    read from `getFactoryAddresses()`.

    The factory's admin can replace them (`updateFactoryAddresses`), so read
    them at the block of the clone in question; a block older than the node's
    state window needs an archive node.
    """

    access_manager_factory: ChecksumAddress
    plasma_vault_factory: ChecksumAddress
    fee_manager_factory: ChecksumAddress
    withdraw_manager_factory: ChecksumAddress
    rewards_manager_factory: ChecksumAddress
    context_manager_factory: ChecksumAddress
    price_manager_factory: ChecksumAddress


def _integer(value: object) -> int:
    # Exactly int: a bool or an IntEnum is not a JSON integer field.
    if type(value) is int:
        return value
    raise ValueError(f"expected an integer: {value!r}")


def _text(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError(f"expected a string: {value!r}")
    return value


def _address(value: object) -> ChecksumAddress:
    return parse_checksum_address(_text(value))


_FUSION_INSTANCE_OUTPUT_TYPES: list[str] = [
    "uint256",  # index
    "uint256",  # version
    "string",  # assetName
    "string",  # assetSymbol
    "uint8",  # assetDecimals
    "address",  # underlyingToken
    "string",  # underlyingTokenSymbol
    "uint8",  # underlyingTokenDecimals
    "address",  # initialOwner
    "address",  # plasmaVault
    "address",  # plasmaVaultBase
    "address",  # accessManager
    "address",  # feeManager
    "address",  # rewardsManager
    "address",  # withdrawManager
    "address",  # contextManager
    "address",  # priceManager
]


# index, version, assetName, assetSymbol, assetDecimals, underlyingToken,
# underlyingTokenSymbol, underlyingTokenDecimals, then nine addresses.
_FusionInstanceTuple = tuple[
    int, int, str, str, int, str, str, int, str, str, str, str, str, str, str, str, str
]


def _fusion_instance_decoder(values: _FusionInstanceTuple) -> FusionInstance:
    # The one constructor for chain data: the deployer chooses the three strings,
    # so every route that reads an instance goes through here.
    # eth_abi.decode returns address fields as lowercase hex strings; the
    # FusionInstance dataclass declares them as ChecksumAddress, so normalize
    # to EIP-55 before constructing — otherwise equality against checksummed
    # inputs (e.g. `to_checksum_address(...)`) silently fails.
    (
        index,
        version,
        asset_name,
        asset_symbol,
        asset_decimals,
        underlying_token,
        underlying_token_symbol,
        underlying_token_decimals,
        initial_owner,
        plasma_vault,
        plasma_vault_base,
        access_manager,
        fee_manager,
        rewards_manager,
        withdraw_manager,
        context_manager,
        price_manager,
    ) = values
    addr = to_checksum_address
    return FusionInstance(
        index=index,
        version=version,
        asset_name=sanitize_onchain_text(asset_name),
        asset_symbol=sanitize_onchain_text(asset_symbol),
        asset_decimals=Decimals(asset_decimals),
        underlying_token=addr(underlying_token),
        underlying_token_symbol=sanitize_onchain_text(underlying_token_symbol),
        underlying_token_decimals=Decimals(underlying_token_decimals),
        initial_owner=addr(initial_owner),
        plasma_vault=PlasmaVaultAddress(addr(plasma_vault)),
        plasma_vault_base=addr(plasma_vault_base),
        access_manager=AccessManagerAddress(addr(access_manager)),
        fee_manager=addr(fee_manager),
        rewards_manager=addr(rewards_manager),
        withdraw_manager=addr(withdraw_manager),
        context_manager=addr(context_manager),
        price_manager=addr(price_manager),
    )


# Encoded as a tuple because `Call._view` wraps inputs in a single root
# tuple — but `clone()` returns a *struct* (one ABI tuple), so we use the
# Solidity tuple syntax `(...)` to keep eth_abi decoding aligned.
_FUSION_INSTANCE_TUPLE_TYPE = "(" + ",".join(_FUSION_INSTANCE_OUTPUT_TYPES) + ")"


# FusionFactoryStorageLib.FactoryAddresses: seven addresses, in field order.
_FACTORY_ADDRESSES_TUPLE_TYPE = "(" + ",".join(["address"] * 7) + ")"


def _factory_addresses_decoder(
    values: tuple[str, str, str, str, str, str, str],
) -> FactoryAddresses:
    return FactoryAddresses(*(to_checksum_address(value) for value in values))


_CLONE_ARG_TYPES = ["string", "string", "address", "uint256", "address", "uint256"]

_FUSION_INSTANCE_CREATED = (
    "FusionInstanceCreated(uint256,uint256,string,string,uint8,address,string,uint8,"
    "address,address,address,address)"
)
_FUSION_INSTANCE_CREATED_TYPES = [
    "uint256",
    "uint256",
    "string",
    "string",
    "uint8",
    "address",
    "string",
    "uint8",
    "address",
    "address",
    "address",
    "address",
]
_COMPONENT_EVENTS: dict[str, tuple[str, list[str], int]] = {
    "access_manager": (
        "AccessManagerCreated(uint256,address,uint256)",
        ["uint256", "address", "uint256"],
        1,
    ),
    "rewards_manager": (
        "RewardsManagerCreated(uint256,address,address,address)",
        ["uint256", "address", "address", "address"],
        1,
    ),
    "withdraw_manager": (
        "WithdrawManagerCreated(uint256,address,address)",
        ["uint256", "address", "address"],
        1,
    ),
    "context_manager": (
        "ContextManagerCreated(uint256,address,address[])",
        ["uint256", "address", "address[]"],
        1,
    ),
    "price_manager": (
        "PriceManagerCreated(uint256,address,address)",
        ["uint256", "address", "address"],
        1,
    ),
}


def _component_emitters(
    factories: FactoryAddresses,
) -> dict[str, ChecksumAddress | None]:
    """The factory that emits each `_COMPONENT_EVENTS` event."""
    return {
        "access_manager": factories.access_manager_factory,
        "rewards_manager": factories.rewards_manager_factory,
        "withdraw_manager": factories.withdraw_manager_factory,
        "context_manager": factories.context_manager_factory,
        "price_manager": factories.price_manager_factory,
    }


def _event_values(
    receipt: RpcReceipt,
    event_signature: str,
    abi_types: list[str],
    *,
    contract_address: ChecksumAddress | None = None,
    instance_index: int | None = None,
) -> tuple[object, ...]:
    topic = bytes(keccak(text=event_signature))
    matches: list[tuple[object, ...]] = []
    for log in receipt["logs"]:
        if not log["topics"] or bytes(log["topics"][0]) != topic:
            continue
        if contract_address is not None and (
            to_checksum_address(log["address"]) != contract_address
        ):
            continue
        values: tuple[object, ...] = tuple(abi_decode(abi_types, bytes(log["data"])))
        if instance_index is not None and values[0] != instance_index:
            continue
        matches.append(values)
    if len(matches) != 1:
        emitter = "" if contract_address is None else f" from {contract_address}"
        raise ValueError(
            f"clone receipt must contain exactly one {event_signature} event"
            f"{emitter}; found {len(matches)}"
        )
    return matches[0]


class FusionFactory(ContractWrapper):
    """Wraps IporFusionFactoryProxy. Use `clone()` for a permissionless
    deploy, `clone_supervised()` for the maintenance-manager-gated path."""

    #: Solidity signature of the deployed `clone(...)` entry-point. Exported
    #: so off-context flows (decoders, audit logs, signer UIs) can reference
    #: a single source of truth instead of hard-coding the string.
    CLONE_FUNC_SIG: str = "clone(string,string,address,uint256,address,uint256)"

    #: 4-byte selector of `CLONE_FUNC_SIG` (`0x8697b10a` on the deployed
    #: BASE proxy). Use to identify pending clone txs from raw calldata.
    CLONE_SELECTOR: bytes = function_signature_to_4byte_selector(
        "clone(string,string,address,uint256,address,uint256)"
    )

    @staticmethod
    def decode_clone_result(data: bytes) -> FusionInstance:
        """Decode raw ABI-encoded `clone()` return bytes → `FusionInstance`.

        Useful for simulations and off-context flows where the caller has raw
        return bytes from `eth_call`. Do not use a preview's addresses after a
        separately broadcast transaction; another clone can consume the next
        CREATE addresses first. The address fields are normalized to EIP-55.
        """
        (values,) = abi_decode([_FUSION_INSTANCE_TUPLE_TYPE], data)
        return _fusion_instance_decoder(values)

    def decode_clone_receipt(
        self,
        receipt: RpcReceipt,
        *,
        component_factories: FactoryAddresses | None = None,
    ) -> FusionInstance:
        """Return the Fusion instance actually created by ``receipt``.

        The factory proxy's ``FusionInstanceCreated`` log and the component
        factory logs are correlated by instance index. Missing or duplicate
        events raise ``ValueError`` instead of returning an address that was
        only predicted before the transaction landed.

        Pass ``component_factories`` to accept each component log only from
        its factory: read them with
        ``get_factory_addresses().call(ctx, block=receipt["blockHash"])``,
        since the factory's admin can replace them; the hash pins the
        receipt's own block, which a number may not after a reorg. Without
        it, a component log from any contract counts, and a second one
        raises. If the admin replaces a factory later in the clone's block,
        the read names the new one and the decode raises. The clone was
        mined: do not send another. Fetch the receipt again, in case of a
        reorg: ``None`` means ask later, status 0 that no vault exists.
        Otherwise repeat the read and the decode with it; if that raises
        too, read the factories at the block before the receipt's.
        """
        values = _event_values(
            receipt,
            _FUSION_INSTANCE_CREATED,
            _FUSION_INSTANCE_CREATED_TYPES,
            contract_address=self._address,
        )
        instance_index = _integer(values[0])
        emitters: dict[str, ChecksumAddress | None] = (
            dict.fromkeys(_COMPONENT_EVENTS)
            if component_factories is None
            else _component_emitters(component_factories)
        )
        components = {
            field: _address(
                _event_values(
                    receipt,
                    signature,
                    abi_types,
                    contract_address=emitters[field],
                    instance_index=instance_index,
                )[address_position]
            )
            for field, (
                signature,
                abi_types,
                address_position,
            ) in _COMPONENT_EVENTS.items()
        }
        return _fusion_instance_decoder(
            (
                instance_index,
                _integer(values[1]),
                _text(values[2]),  # assetName
                _text(values[3]),  # assetSymbol
                _integer(values[4]),
                _text(values[5]),  # underlyingToken
                _text(values[6]),  # underlyingTokenSymbol
                _integer(values[7]),
                _text(values[8]),  # initialOwner
                _text(values[9]),  # plasmaVault
                _text(values[10]),  # plasmaVaultBase
                components["access_manager"],
                _text(values[11]),  # feeManager
                components["rewards_manager"],
                components["withdraw_manager"],
                components["context_manager"],
                components["price_manager"],
            )
        )

    def get_factory_addresses(self) -> Call[FactoryAddresses]:
        """Read the component factories this FusionFactory clones with.

        Pass ``block=`` to ``.call(ctx)`` to read them at a clone's block.
        """
        return self._view(
            "getFactoryAddresses()",
            output_types=[_FACTORY_ADDRESSES_TUPLE_TYPE],
            decoder=_factory_addresses_decoder,
        )

    @classmethod
    def decode_clone_calldata(cls, calldata: bytes) -> CloneArgs:
        """Decode raw `clone(...)` calldata (selector + ABI-encoded args) → `CloneArgs`.

        The name and symbol are raw: exactly what the signer would send, so
        re-encoding them gives the same bytes. Unlike `FusionInstance`, they
        may carry control or invisible characters; escape them before display.

        Symmetric to `decode_clone_result` but for the *input* side: pulls
        asset name / symbol / underlying / owner / etc. out of a pending tx's
        `data` field. Operator notification flows use this to render a
        human-readable summary of a sign request before the broadcast.

        Raises `ValueError` if the selector does not match `CLONE_SELECTOR`.
        Address fields are normalized to EIP-55 checksum.
        """
        if len(calldata) < 4 or calldata[:4] != cls.CLONE_SELECTOR:
            actual = calldata[:4].hex() if len(calldata) >= 4 else "<too short>"
            raise ValueError(
                f"calldata selector 0x{actual} does not match "
                f"FusionFactory.clone selector 0x{cls.CLONE_SELECTOR.hex()}"
            )
        values = abi_decode(_CLONE_ARG_TYPES, calldata[4:])
        (
            asset_name,
            asset_symbol,
            underlying_token,
            redemption_delay_seconds,
            owner,
            dao_fee_package_index,
        ) = values
        return CloneArgs(
            asset_name=asset_name,
            asset_symbol=asset_symbol,
            underlying_token=to_checksum_address(underlying_token),
            redemption_delay_seconds=Period(redemption_delay_seconds),
            owner=to_checksum_address(owner),
            dao_fee_package_index=int(dao_fee_package_index),
        )

    def clone(
        self,
        asset_name: str,
        asset_symbol: str,
        underlying_token: ChecksumAddress,
        redemption_delay_seconds: Period,
        owner: ChecksumAddress,
        dao_fee_package_index: int = 0,
    ) -> Call[FusionInstance]:
        """Deploy a full Fusion vault stack.

        Returns a `Call[FusionInstance]`:
          * `.call(ctx)` previews the next CREATE addresses without changing
            state. Use this only inside an atomic simulation.
          * `.send(ctx)` submits the real tx → `RpcReceipt`. Pass that receipt
            to `factory.decode_clone_receipt()` for the created addresses.
        """
        return self._view(
            self.CLONE_FUNC_SIG,
            asset_name,
            asset_symbol,
            underlying_token,
            redemption_delay_seconds,
            owner,
            dao_fee_package_index,
            output_types=[_FUSION_INSTANCE_TUPLE_TYPE],
            decoder=_fusion_instance_decoder,
        )

    def clone_supervised(
        self,
        asset_name: str,
        asset_symbol: str,
        underlying_token: ChecksumAddress,
        redemption_delay_seconds: Period,
        owner: ChecksumAddress,
        dao_fee_package_index: int = 0,
    ) -> Call[FusionInstance]:
        """Same shape as `clone()` but gated by `MAINTENANCE_MANAGER_ROLE`."""
        return self._view(
            "cloneSupervised(string,string,address,uint256,address,uint256)",
            asset_name,
            asset_symbol,
            underlying_token,
            redemption_delay_seconds,
            owner,
            dao_fee_package_index,
            output_types=[_FUSION_INSTANCE_TUPLE_TYPE],
            decoder=_fusion_instance_decoder,
        )
