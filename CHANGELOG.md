# CHANGELOG

<!-- version list -->

## v4.6.0 (2026-12-28)

### Bug Fixes

- **mcp**: Tell clients to treat on-chain text as data
  ([`7da4337`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/7da433768e821023ea84a49c6622948140523802))

- **sdk**: Accept single-sided liquidity in Uniswap V3 and Ramses V2
  ([`fd9be14`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/fd9be14893b4262e7ae0f1e55a7a1cb69f3661bf))

- **sdk**: Accrue interest and pin the block in Morpho vault snapshots
  ([`66e8311`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/66e8311cf1714068c32fb432d1fcddee43629bb8))

- **sdk**: Bound the memory that calldata with shared offsets can take
  ([`13960cb`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/13960cb502fdaa90d966fff73cae3311101aa6da))

- **sdk**: Check a hash-pinned Morpho snapshot is still canonical
  ([`6c9ed6d`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/6c9ed6db129e8fd41b73e31e13f4a3257b22e8ac))

- **sdk**: Check address digits whatever the prefix, refuse whitespace
  ([`f4c49e0`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/f4c49e0f3d7b036d6ec0b305276856521445ed95))

- **sdk**: Check every action of a one-shot batch in the preflight
  ([`76661eb`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/76661ebb64c7c1cb69e3c98e14bd05642577e5d8))

- **sdk**: Check every Morpho snapshot is still canonical
  ([`74f0747`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/74f0747779d2922323c3d5e297add60069f00b59))

- **sdk**: Check the number of Multicall3 results per chunk
  ([`c866696`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/c8666961de2cedd94024f33f6b02dbeb1ac950c8))

- **sdk**: Checksum the address FuseWhitelist.get_fuse_by_address returns
  ([`365b16a`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/365b16ab545cf2250f60ed3bfd718e93cbe24e23))

- **sdk**: Decode HyperCore spot grants and name the newer markets
  ([`fe55fab`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/fe55fabb628a838cb5046a05e7dd586e2d633d9b))

- **sdk**: Decode the substrate layouts deployed vaults grant
  ([`49d537a`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/49d537a0e31bd83530ee7763fd9e8045b1e3759f))

- **sdk**: Drop the TAC and Botanix chains
  ([`69177cd`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/69177cdfa5eb11219cdea2fd52677e8aadb628e6))

- **sdk**: Encode every item of a one-shot iterable
  ([`320af5b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/320af5ba27ceefe2b0d161bff56c409f6231a923))

- **sdk**: Flag substrate words whose padding the contracts compare
  ([`f423b28`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/f423b28ad65b62381192ee11a320e15f962622c6))

- **sdk**: Follow the dependency graph through cycles
  ([`a244273`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a244273bbeaeeca9060e9b4ba37a45292104bc1d))

- **sdk**: Format a negative amount with its own digits
  ([`d3b4b19`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/d3b4b19de758d0c9f54102aad3c94047d6dd5542))

- **sdk**: Harden Morpho snapshots against idle markets and odd answers
  ([`0b8e0b4`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/0b8e0b43bd62296b53ebb8d311e9b2c42f060c54))

- **sdk**: Keep a Morpho vault snapshot when its event scan cannot finish
  ([`7d35c10`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/7d35c10166947152672c5b28bdf1222b082e7315))

- **sdk**: Keep external state actions passed as an iterator
  ([`4378c2a`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/4378c2a8d8754fdb5302af9c6d738b8dbba6bc53))

- **sdk**: Keep the fraction of an asset unit in the high-water mark
  ([`cf0199e`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/cf0199eab762e695a893fc43add6d0bd9dbb7174))

- **sdk**: Keep the vault's e-mode in a default Aave V3 supply
  ([`41e1f1b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/41e1f1bdc3f63b218aad28bff340049ef96f063c))

- **sdk**: Leave market 0 out of the update reach
  ([`386fd68`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/386fd68f1508da0c0941f54a9906de6f43a9efe8))

- **sdk**: Read a hash-pinned Morpho snapshot by its hash
  ([`9ced937`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/9ced93707af70b3ac774fc1fa277ff730ef9d2bd))

- **sdk**: Read Morpho vaults and markets from the chain
  ([`1bfaeae`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/1bfaeae0147ea76bee19057c2fb16ccb99659bd0))

- **sdk**: Refuse a pending block without a hash as a Morpho snapshot
  ([`8f32728`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/8f327280b3fa473fc0d59dadabb213be4f338ad3))

- **sdk**: Refuse an address with a wrong EIP-55 checksum when encoding
  ([`cdfa441`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/cdfa441e57173a82fdcab402378e09243abf4893))

- **sdk**: Refuse Euler V2 substrate flags that are not booleans
  ([`fe37a4f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/fe37a4f1932e53100288619ab4f33b537f8f46b4))

- **sdk**: Refuse HyperCore values the fuses reject and compare the NAV by pending state
  ([`b8741c8`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/b8741c8ad0df1bf915f7d8350b187f2958576423))

- **sdk**: Reject a Merkle proof node that is not 32 bytes
  ([`faf2629`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/faf26295996a7f4721a932a7e321adfe351acaff))

- **sdk**: Report a read the node refused instead of an absent value
  ([`ee73353`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ee73353d1f173b57be6df40a21f451732083703d))

- **sdk**: Report the high-water mark in assets per share
  ([`6156a97`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/6156a97fabd0e2d9937d81df303aa2090c81106d))

- **sdk**: Report WithdrawManager getters that fail instead of a plain zero
  ([`5cf04df`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/5cf04df55d322a475e6e90e6c5843f7cc86ae345))

- **sdk**: Sanitize the names HyperCore tokens and perp markets carry
  ([`063d354`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/063d3541efc6505b3a84fe98678b393a010d1ca2))

- **sdk**: Sanitize the on-chain text of FusionInstance
  ([`5c56c5d`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/5c56c5d7516151fd1cb7cee80c025f10f56c54f2))

- **sdk**: Say what a failed Morpho event scan leaves unknown
  ([`df7c2f4`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/df7c2f4d290dd2c2695b040c513f66aa24f293f3))

- **sdk**: Show the grants of market 62 and advise only removing its edge
  ([`79d596d`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/79d596d971979021a5b5ade7dcd30dfaa8bf5eea))

- **sdk**: Size a release by what capped requests can redeem
  ([`54584bf`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/54584bf199f61e63f595af744d15f4dd682280be))

- **sdk**: Size pending withdrawal shares for the release timestamp
  ([`030dd00`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/030dd003b9903bbbd58f715ac268997f3590210a))

- **sdk**: Use the active Aave V3 supply fuse on Base in guides
  ([`1e6dbbe`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/1e6dbbe3b7e6d7bd817dcb21aca73d2bf0b80cd1))

- **sdk**: Validate Morpho market IDs before ABI encoding
  ([`264d7da`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/264d7da2824eb5d959fd25fca8bb3273e87bf727))

- **sdk**: Warn about grants whose padding the contracts compare
  ([`6c05f20`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/6c05f20a6e02a445bcc7c0153adb717d266e5178))

- **sdk**: Warn about unread values validation counted as absent
  ([`8183011`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/8183011e33e33082a8acc88ea1d322fe3f798184))

### Continuous Integration

- Pin actions/upload-artifact by commit SHA
  ([`aab3129`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/aab3129b4290932c41f7d9a96b148e6121bd51a3))

- Test on Python 3.14
  ([`566e2ba`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/566e2ba916db449505e22a4e1cb51ea79832954b))

### Documentation

- Point package, skill and plugin links at ipor.io/docs
  ([`0f1d755`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/0f1d7553b41b686d2c5511aeb9a33dcf775b1cee))

- **sdk**: Name the virtual balance as an Aave V3 liquidity limit
  ([`a890788`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a890788687e0ee87a18df066a12d69c434291afd))

- **sdk**: Say the Merkl wrapper claim must list every token paid out
  ([`0e209f4`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/0e209f47eacbae4ac0659c308ba3c884ba3bef04))

### Features

- **sdk**: Add a JSON-RPC client of the SDK's own beside web3
  ([`0e2adbe`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/0e2adbe5c71d8990d8e00edb82df59207561c25a))

- **sdk**: Add MerklClaimFuse
  ([`bb2bb20`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/bb2bb2035f158e5309dfe1cb15b99f09378bab91))

- **sdk**: Encode the newer ERC-4626 supply fuse ABIs
  ([`6967fc3`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/6967fc3b88edbf004353c35492edc66b621a5b91))

- **sdk**: Encode Uniswap V3 swaps through several pools
  ([`1af33b9`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/1af33b98df6751245648cc15be1fb2787bd42024))

- **sdk**: Release funds against an expected reserve
  ([`2e439ad`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/2e439ad7c303eac6de807e39f2cea3c7c01089db))

- **sdk**: Warn when a grant leaves a token recipient to the alpha
  ([`a15343c`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a15343cbc887ce28344f71d6d285d8ad99e95992))

### Refactoring

- **sdk**: Keep the supply fuses sharing the ERC-4626 encoder unrelated types
  ([`6d80202`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/6d8020273246711f0d28f81b60c229b7655be69e))

- **sdk**: List extraData in the block shape
  ([`7df954d`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/7df954d3cbcffee785584298649a3d4013ab48a5))

- **sdk**: Take hashing and address helpers from eth_utils
  ([`ea37470`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ea37470130e2ae7e0b42eef8df0379f212fc1a9f))

### Testing

- **sdk**: Check Morpho vault snapshots live on Base too
  ([`c66c00c`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/c66c00c3b3834519391509424078246344ee429c))

- **sdk**: Explain why two tests keep a deprecated Base Aave fuse
  ([`07ccbae`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/07ccbaed86172ef21fc1acbb428352041ac60429))

- **sdk**: Group the Merkl claim fuse with the Ethereum fuse addresses
  ([`c900341`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/c900341d671080c9531562cea57221c495dade95))

- **sdk**: Pin that the calldata read bound grows with the calldata
  ([`662d0d1`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/662d0d1dfc1edfb06afad09af67d66b5fda73fd8))

- **sdk**: Prove typed swapper words are not read as selectors
  ([`aa6e1fe`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/aa6e1fe2374c9c3b485b8b602892b008e6d7f6e9))

- **sdk**: Retry the Solidity source fetch on a transient GitHub answer
  ([`3e91eff`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/3e91eff7f8aa479e1154c20378316fed27492151))

- **sdk**: Take hashing and address helpers from eth_utils
  ([`95848cc`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/95848cc888d8dc322703719b7c1d68a5f6d794b1))


## v4.5.0 (2026-12-16)

### Bug Fixes

- **mcp**: Name every preview feature in the quickstart
  ([`89ff991`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/89ff9919e1eb23840b5a217dd168e7720b9c3b12))

- **sdk**: Accept an already known raw transaction
  ([`62a3965`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/62a396545446529383c78209c9435156af5ca688))

- **sdk**: Bound only the HyperCore valuation, not its display legs
  ([`bd3cd1f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/bd3cd1fa96baf1948260d3f859b0a189a2f9119d))

- **sdk**: Check the assets of every granted EulerSwap pool for a price
  ([`421870a`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/421870ac247d70aea74e3b98de5a391c3393b888))

- **sdk**: Decode custom errors with tuple parameters
  ([`c924204`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/c924204c7a4f2e703a8203bcd78b74e6be138071))

- **sdk**: Decode the errors of the 2026-11-19 contracts
  ([`a0408a1`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a0408a134b4a3a4a1956740d44e2e3e92b7cfd14))

- **sdk**: Format HyperCore amounts without floats
  ([`6dc7e56`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/6dc7e56acbae179aa200e5e6e8fe51f5a770c12e))

- **sdk**: Judge an execute-free simulation by all its calls
  ([`05734b3`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/05734b3427903571d64d83d2f2ee26d7cf86642d))

- **sdk**: Keep the earlier HyperCore vault info shapes type-checking
  ([`de1eede`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/de1eede56c114ce8afa6821b518e459ce62862a3))

- **sdk**: Keep the granted Euler debt readable beside an unreadable pool
  ([`a3fcd32`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a3fcd329899d47bf6781877dac0bcb2e2a3dd21d))

- **sdk**: Keep web3's post errors and match only an exact already known
  ([`218d40a`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/218d40a110712cf6b9f51cc90dbfbac01ef575c6))

- **sdk**: Mirror the HyperCore NAV read order and grant checks
  ([`4167b12`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/4167b12b08ef056634713ad290defa68a819dac7))

- **sdk**: Name the market 7 balance fuse in the Hyperlend fix hint
  ([`a45741a`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a45741a93eb8ea5dccbd0c02b479d0c5cf87904b))

- **sdk**: Price HyperCore perp equity through the USDC oracle
  ([`3384d54`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/3384d540820cda04f5ba5afc3bfa4c4558effe3c))

- **sdk**: Raise on HyperCore NAV values that leave int256
  ([`6b550db`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/6b550db7412e7105ef86717e8e92f569d97e656e))

- **sdk**: Read EulerSwap pool assets before asking for their code
  ([`87e6993`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/87e6993b237047e50ca28153807749669509c1eb))

- **sdk**: Read the borrow vaults of a granted EulerSwap pool for its health
  ([`e63b84e`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/e63b84eb048f48b0113b5022313d9be5fc3e64e1))

- **sdk**: Read the v11 HyperCore pending state
  ([`877c184`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/877c184328e1e0e72e3e2a3941a076a149f4cf6d))

- **sdk**: Reject a malformed vault address in the Euler sub-account
  ([`3de9575`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/3de95753eec9a07c01cc159f4d2368cfd7cb5849))

- **sdk**: Reject function-typed custom error parameters
  ([`cf9d1af`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/cf9d1afd74eeacfa7e4aa8d68e04c5d49389e530))

- **sdk**: Tell EulerSwap pool entries from Euler vaults
  ([`c3b8f90`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/c3b8f90ffdf9db6297a152d12a281399548be81c))

### Build System

- Canonicalize struct error parameters
  ([`96b82fe`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/96b82feff20e700f902da26ce75c7c36b4fed71b))

- Keep the cutoff fixture's wheel bytes stable
  ([`80a5af5`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/80a5af508a6c642fd1a916dde561b4d4be4f9eec))

- Refuse dependencies uploaded less than 14 days ago
  ([`6bae738`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/6bae7381f1df7d4a6b9cca34f5168308723b5c80))

- Refuse unencodable signatures in the previous output
  ([`32fbd8a`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/32fbd8a024b41275ac0b314d0865145af118ff96))

- Stop on import aliases in error parameters
  ([`a11ff62`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a11ff62399e9057bed9977287a068cf4baff7ad3))

- Stop on spaced array suffixes in error parameters
  ([`67f065a`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/67f065aa5e6cb8f94033431e007e935aecf9f07f))

### Documentation

- Correct the redemption lock history and document Euler substrate decoding
  ([`388d488`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/388d488216b0a58581da8d499718afce08fb2188))

- List every hosted MCP tool and link ipor.io/docs
  ([`7d08453`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/7d0845317d5dc51a3d87f5f6547ff363fee9835c))

- Require a release commit for the error registry
  ([`8403812`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/84038124f472fb56576d49f65d4ccbf8b924804c))

- **sdk**: Describe relayed HyperCore deposits as the vault authorizes them
  ([`1e8b0bb`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/1e8b0bba7e32b87b131025413537e30417203c68))

- **sdk**: Describe the HyperCore NAV-jump checks
  ([`cbd9818`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/cbd9818dbd27b54d724b0335b32ba00f4cbabb96))

- **sdk**: Describe the v11 HyperCore checks as the contracts make them
  ([`4199c19`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/4199c19a00347a4f9173a5721c4e77582e168983))

- **sdk**: Describe the v11 HyperCore deployment
  ([`2cfae1d`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/2cfae1dbfca193f7ef04a923b8c0ad3f330ff0bb))

- **sdk**: Describe which post errors send raises
  ([`3d93828`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/3d93828a8ebd727692a34319a557ab9718840932))

- **sdk**: Require a pool grant before an EulerSwap deploy
  ([`d40ed96`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/d40ed9609e9976367a5868a077ebac1af8e92e56))

- **sdk**: Say whose redemption lock a deposit starts
  ([`66e6112`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/66e6112d07b70a0541e0ca7746010cba0d1a57b9))

### Features

- **hyperlend**: Add the Hyperlend preview package for market 63
  ([`24d52f5`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/24d52f5514d0b87ef51237990fdad80cca62d1a7))

- **mcp**: Point clients at the SDK examples index
  ([`2102cd8`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/2102cd853a42d28d1098153c85fe3d92108cbf85))

- **sdk**: Add EulerV2Substrate.to_bytes
  ([`bb8cf19`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/bb8cf1925b965c94339be88963f76fb811bab09e))

- **sdk**: Bind clone component events to their factories
  ([`45fdf14`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/45fdf14a90a5f36d35748ac29adbdb8c9b8eaab0))

- **sdk**: Decode EulerSwap pool entries of market 11
  ([`4952fcf`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/4952fcf63f7d19de9254806f536c31db7d9424fa))

- **sdk**: Encode and decode HyperCore config key 12
  ([`70046cf`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/70046cf9c375caa56ba501b6050bd11666f484c9))

- **sdk**: Encode EulerSwap pool entries for market 11
  ([`ea180b9`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ea180b997878e8603e901ab0c6d8b8864358c54d))

- **sdk**: Label EulerSwap pool entries in decoded substrates
  ([`274a875`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/274a8755c3a232ec66d308503ff6ec806daac0bb))

- **sdk**: Read FusionFactory's component factory addresses
  ([`3d93bd8`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/3d93bd87e5ada1dfc68ed4423235262031b12056))

- **sdk**: Report a dependency on a market without a balance fuse
  ([`d297ffe`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/d297ffe79eb6a2b79ca05af6990df387404712b6))

- **sdk**: Report an undefined reconciliation percent as None
  ([`13073e8`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/13073e87b78f3feaf724ceda6a445e0eece85f16))

- **sdk**: Show the HyperCore perp price in vault info
  ([`8ad2ba6`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/8ad2ba6f03bdc1e14a0494c6bd78edc0273a1247))

- **sdk**: Show the HyperCore rewards binding in vault info
  ([`b30ba45`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/b30ba450c2bdf09a3724ba87a75baebbad20b0a5))

- **sdk**: Tag a rejected raw transaction with its hash and nonce
  ([`64b8dcd`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/64b8dcdd3a78d4e2f7197d999ffa07c13df28929))

- **sdk**: Warn about a Hyperlend asset the ERC20 market does not track
  ([`6556653`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/6556653dce5e90dcdb08fb39bd680e8cdf66fe3e))

- **sdk**: Warn about EulerSwap pool debt the balance fuse leaves out
  ([`f523c56`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/f523c566ed5226665ef1336614073de4bb5927d0))

- **sdk**: Warn when HyperCore perp equity is uncounted
  ([`70a13d9`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/70a13d9729bfe232d85629ff00874e41e4614be8))

### Refactoring

- **sdk**: Keep retired Fusion errors decodable
  ([`3db2c90`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/3db2c90b42402244ecc49e72ee3f4e2ed71b1244))

- **sdk**: Move the ABI parameter splitter below errors
  ([`404fe68`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/404fe6865f192928ff5e7deb2c475fdf393a25e9))

### Testing

- **sdk**: Decode the v11 pending state from hand-built words
  ([`2dccd60`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/2dccd60583db156b848db8bf7ee904391ac1b89e))

- **sdk**: Expect the cached HyperCore value while an action is pending
  ([`d3458ec`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/d3458ec301d5058775bfd86bff99e31340ff96c1))

- **sdk**: Keep whole accepted answers out of the already known negative property
  ([`dfa0f75`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/dfa0f75f5a8ada4a704a5739f56ef9f99e4d44be))

- **sdk**: Move the EulerV2Substrate tests beside the encoder tests
  ([`fa9c73e`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/fa9c73ed15d5a01b77be18c227cd8878e52c1616))

- **sdk**: Pin the local clock in the fixture wheel stability check
  ([`a1abbf9`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a1abbf96e7cc422f71eda5e39e8b1241b8fa669f))

- **sdk**: Pin the user message a rejection carries through pickling
  ([`3f23354`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/3f23354067a12a7b75086cbfc8c59c513446be2b))

- **sdk**: Pin the v11 HyperCore deployment
  ([`0be0057`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/0be0057c32b5ca75887e6d29b541b989262e9dae))

- **sdk**: Read the v11 HyperCore vault in the live tests
  ([`4c7b9a3`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/4c7b9a3ddebaf398738835f81f20456eb1d8cdc0))

- **sdk**: Run the EulerSwap simulation on the redeployed fuses
  ([`6ec90bf`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/6ec90bf705228c2a44c0e9980861beac584b2cef))


## v4.4.0 (2026-12-01)

### Bug Fixes

- **sdk**: Cap preflight's rounding allowance at 1 bps of totalAssets
  ([`52a8336`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/52a8336c7b10c967cb15df0a72967fca025f5a31))

- **sdk**: Carry the tx hash when a send's outcome is unknown
  ([`f8c4b61`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/f8c4b610eaccde894938ad0ba9b40471842fadf0))

- **sdk**: Decode Term Finance REPO_TOKEN_HOLDING substrates
  ([`d5e8cbf`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/d5e8cbfd3104d31ce646a1c70a8372fdb9eca87b))

- **sdk**: Detect stale ERC20 caches with zero live holdings
  ([`2cd7307`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/2cd73077f407b187a38531d52b67fbb425838607))

- **sdk**: Downgrade a precompile revert only on HyperEVM
  ([`a9e3ee4`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a9e3ee49d13cb83b734a25a02b9bafba46ba4178))

- **sdk**: Flag unknown substrate type tags instead of decoding them
  ([`bab3319`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/bab33198646880bb032b6a3a2272312b96fe1edf))

- **sdk**: Map unrecognized reverts at gas estimation
  ([`13406d5`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/13406d56d9978fe293e2db29e6ad5b4e7c6473c1))

- **sdk**: Never re-post a raw transaction on an HTTP retry
  ([`58d9ed2`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/58d9ed2beb2613a6d7f7756a81e3904e65427f33))

- **sdk**: Preserve known zero USD prices in reconciliation
  ([`f10a716`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/f10a71697f7178b74cd42b12068a4e7b4673891d))

- **sdk**: Probe the HyperCore precompiles before calling it inconclusive
  ([`c5bfc29`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/c5bfc29d977a73fceb516a25d9c0dd240cb30ad5))

- **sdk**: Raise ValueError for calldata with an overflowing ABI length
  ([`613c577`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/613c577d3dd86dd39133152d6d3b7e6e43d9784b))

- **sdk**: Reject noncanonical substrate words instead of decoding an address
  ([`bc69698`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/bc69698cb46281ee81e7082a9fb965f38987ed71))

- **sdk**: Report HyperCore precompile reverts as unsimulatable
  ([`e8aa818`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/e8aa8184e8a3af9b37c1622447dc5f0bc7c4262b))

- **sdk**: Report Term Finance lending health as unknown instead of skipping it
  ([`74e58e8`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/74e58e8e67aedc74bb6e3ea24f9dcd655cae7c98))

- **sdk**: Treat a retrying provider's RPC error as an unknown outcome
  ([`84ee1c9`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/84ee1c9296bcf8b61f892f79b3d279b0a374bf76))

- **sdk**: Warn when preflight skips the simulation
  ([`7c84732`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/7c8473221e8b1bd13e0275974c3727a5d9eb4435))

- **sdk**: Warn when the HyperCore pending state is unknown
  ([`1ceae2a`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/1ceae2af40d5d56f461e6300d20d877197ad39e3))

- **sdk**: Warn when the HyperCore state or its balance fuse value cannot be read
  ([`e1ab510`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/e1ab5106668705a290292f057e88df7579817b19))

- **sdk**: Warn when totalAssets is zero but the reconstructed sum is not
  ([`53993e5`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/53993e5807c0844d83025c7e72d886f3af426cea))

### Continuous Integration

- Install the publish job's dependencies with --locked
  ([`9777086`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/9777086e1140fe39e7d7cadbb8be3c9c7c236b4e))

### Documentation

- Describe preflight's simulation findings in AGENTS.md
  ([`40e1b16`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/40e1b1679f53f9b7c93b304c835c6eeb947c24fb))

- Install the HyperCore preview beside hyperliquid-python-sdk
  ([`a2c9ea4`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a2c9ea498537df36034a8d1ebb8f1e9ca9637358))

- List from_url first for a context that can send
  ([`2b9479b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/2b9479b46057f8f111653bd2d5b37ba329301ade))

- Map each swapper ABI revision to its deployments
  ([`6364060`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/63640601d43e56f14ba235fd22e08360ce42565a))

- Name the Hyperliquid SDK method for evmUserModify
  ([`ea4e0ab`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ea4e0abc24356444d362095f0e96c6003a54f6f8))

- Say that a totalAssets drop passes a critical-only gate
  ([`8fce1e3`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/8fce1e368a8fb5ae6482fcd3a68bba26babb039b))

- Say that pip reports the eth-utils conflict on install
  ([`2af01c3`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/2af01c36cb7e682921549b5f35f00b2e9d2d8e54))

- **cli**: Say that a totalAssets drop does not set the exit status
  ([`fc07052`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/fc07052a1801b069cb23aa7ca34df4b1b6677cb5))

- **sdk**: Add a timelock example on Arbitrum
  ([`5fcbbf7`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/5fcbbf72decb0f693adfa7795830069f269e8bc1))

- **sdk**: Cancel a queued change in the timelock example
  ([`6c594d7`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/6c594d75fc3ccb8600c939c806085df6da83daf1))

- **sdk**: Check the Aave example against the aToken
  ([`6061ec8`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/6061ec891a98e9e3b5a63fe8eee8d7e314e0c0e8))

- **sdk**: Credit the 7-day expiry to OpenZeppelin
  ([`00205af`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/00205af14870a606e437c19619173bdb0e10c0d7))

- **sdk**: Derive the Euler examples' sub-account from the substrate
  ([`3db9b92`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/3db9b923f8e3f02702000dbe6910211e8d577436))

- **sdk**: Describe how a lowered delay takes effect
  ([`fc06faa`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/fc06faa031f90900671c3306da51ef3b733f7353))

- **sdk**: Drop the false self-grant claim from examples
  ([`bcd338d`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/bcd338d1a90614a0e198e9e7c58ffcd2cf74adac))

- **sdk**: Label the actor collapse in the timelock example
  ([`9567baf`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/9567baf20d29c16ac3896dc740cef786f8dd4aad))

- **sdk**: Point the Period(0) grants at the timelock example
  ([`b2bbc1b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/b2bbc1b304afc6817a32c3e39ee06ec7bd30f00d))

- **sdk**: Read Euler debt through EulerV2VaultReader
  ([`c483285`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/c483285939f080dce1bed913541a0fafcc4490e9))

- **sdk**: Require a year of interest in the Aave example
  ([`027c2d8`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/027c2d8bd5ba2c8f71653d37f32f6b613561138a))

- **sdk**: Say which provider retries send detects
  ([`442e82b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/442e82b35a41e24388e5e1f2ab45905db7c7fdc0))

- **sdk**: Say why a crosschain chain slot is rejected, per substrate type
  ([`4fad0df`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/4fad0dfad0976e7092ba98b0a6b30c2999e6f6e6))

- **sdk**: Tie the guardian's zero delay to pausing
  ([`58ed3f7`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/58ed3f76205a4a2c821c73e77f2e874d328c908f))

- **sdk**: Tighten the resend guidance in the send docstrings
  ([`e541265`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/e541265b6d23761c3afc36485cda8f0b9b3b6c48))

### Features

- **cli**: Take the totalAssets drop tolerance in preflight
  ([`90f634e`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/90f634e28730d28c34393d9a7ba5fe89ec2d2693))

- **sdk**: Accept an explicit nonce when sending
  ([`2150113`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/21501139498a75c94dd860714e1fef11e3b5116a))

- **sdk**: Carry the nonce on an unknown send outcome
  ([`2984949`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/2984949e2c03e4fe0af2b5c4265c5d0b862dcf96))

- **sdk**: Catch a swapped HyperCore pre-hook pair
  ([`58d43c4`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/58d43c41d6575c79ce6027201586872a713dfd53))

- **sdk**: Check the HyperCore balance fuse against what it should report
  ([`ee51294`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ee51294c5c437a784747c5425399b49dcec739a1))

- **sdk**: Deprecate UniversalTokenSwapperFuse's implicit ABI
  ([`e8acc20`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/e8acc201da2358c84295d7bf792469c8f4387b5f))

- **sdk**: Export the Euler V2 vault reader
  ([`91336c2`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/91336c2cbedcafacceedd6d497b7bb2e1d246a33))

- **sdk**: Give the exact HyperCore fuse difference in a mismatch
  ([`7d7635f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/7d7635f40ca38df76187784571eb83b8429e07cc))

- **sdk**: Warn when a preflighted batch lowers totalAssets
  ([`e6a11d5`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/e6a11d50bc0597ef39b4c88f20dfed00ccf477d4))

### Refactoring

- **mcp**: Type preflight finding checks with PreflightCheck
  ([`6ebe043`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/6ebe0430ab303fbdd4fd77357d25a363d904afb8))

- **sdk**: Type Aave V3's LTV and threshold as LtvBps
  ([`bac7541`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/bac7541748bd541865fbce509f0ee181ae7fe2e9))

### Testing

- **mcp**: Extend the abuse corpus with injection and oversize classes
  ([`fd868a3`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/fd868a3fd55c0b4f2a6c37b1e5585334ef4cd8a6))

- **mcp**: Injection abuse corpus with a per-tool coverage gate
  ([`9daceab`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/9daceab4719f53a4774410f51fe7d7efbd302bb6))

- **mcp**: Non-hex oversize payload
  ([`50e7ed2`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/50e7ed25575a4474e4e309245eda6a3e7f564bc7))

- **sdk**: Add property-based tests for encoders and decoders
  ([`f6347cf`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/f6347cfe5045621fba0bcb8d68f2b06474161cf9))

- **sdk**: Admit the valid Term Finance tag 2 in the unknown-word property
  ([`7d4130b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/7d4130bffd5a07468050b9f3dfeb2e5c2f03aa53))

- **sdk**: Check the guide's README anchors against the headings
  ([`7bea8ef`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/7bea8eff9060abc09cfa70a63e5459a52749b5e7))

- **sdk**: Check the HyperCore fetch mock against its signature
  ([`53e5b6b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/53e5b6b9ef0c89efca59fe643292ed0d57a10697))

- **sdk**: Close gaps in the gate checks found in review
  ([`2a1b3ae`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/2a1b3ae15f0c86789c3789c46cf1921eedc79f98))

- **sdk**: Cover gas estimation's error paths
  ([`fb92305`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/fb923051fae0e1a05af8f568cc2847a741ab3678))

- **sdk**: Drop a redundant package import from the property tests
  ([`ead68b2`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ead68b2d5771fe6902c202dc5059c6116d56c623))

- **sdk**: Gate the gates with a collection floor, config ratchet and stdio check
  ([`141d490`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/141d490a03dfaaa7731a1589f59c94458c99ba72))

- **sdk**: Gate the HyperCore live tests on Core state at the pinned block
  ([`ad53411`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ad534118511a6e64fe971e03032a4a7bcf76b3ae))

- **sdk**: Hold pyright directives in stubs to the config snapshot
  ([`74cc1ec`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/74cc1eca09b9ae937379e6850de397c561a2c1c3))

- **sdk**: Named mutation corpus with attributed kills
  ([`0c58ec1`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/0c58ec14059422db7822ae29a9e24da38a744612))

- **sdk**: Pin a precompile revert of a read alone in preflight
  ([`4e4b947`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/4e4b947fadc2086186a090b75f83a5417732d588))

- **sdk**: Pin Morpho position calldata, one-unit utilization and market names
  ([`d8da4d3`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/d8da4d388295dad6b186f235eccc82f1c69c1ad7))

- **sdk**: Pin the accepted Euler sub-account boundaries
  ([`5641c6d`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/5641c6d0f874225f1cf0f755f396bc4d8680de4a))

- **sdk**: Pin the looping example's 2% swap slippage
  ([`b07a968`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/b07a9681262e8fed999b5b70f3f2aa39fda29fd3))

- **sdk**: Pin the looping example's fail-loud helpers
  ([`dbf828f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/dbf828fa2dd337c386b6790cb99841a3677722a8))

- **sdk**: Pin the send path's connection and retry checks
  ([`6677e19`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/6677e19aa247f67b0236634d40b59fc05be559e5))

- **sdk**: Property-test the Euler V2 substrate decoder
  ([`884153b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/884153bd38c1f5c1c426887b94cd1205b4468e79))

- **sdk**: Share the fake simulation builders with crosschain tests
  ([`f00b8b0`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/f00b8b0331755dea4e781593c1f96e6bdea314c6))

- **sdk**: Slug repeated README headings as GitHub does
  ([`f96f786`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/f96f78634ee7b5dd5a49ef627edba49ad89fa295))

- **sdk**: Strengthen the property tests after review
  ([`b35212a`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/b35212a1b023d603f3016d69814c35819979a2db))

- **sdk**: Substrate decoders against independently packed words
  ([`79cfea5`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/79cfea5e755c2100dd406f3282426abc1f7b12e1))

- **sdk**: Tell XOR from OR in the Euler account test
  ([`9b1103f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/9b1103f9379ef9c17cf8086af9d39b2a760e794a))

- **sdk**: Witnesses for validation behavior the examples left open
  ([`4cf58b7`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/4cf58b73be7f1084ca4d56571ff13cb062422c47))

- **sdk**: Word the corrupted-batch generator docstring precisely
  ([`257048c`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/257048c545e5f3ed791d55e9ebc8517d27305aa6))


## v4.3.0 (2026-11-19)

### Bug Fixes

- **mcp**: Omit a fuse's market keys when it serves none
  ([`5ab28fb`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/5ab28fbb44fc83e5f8bfdbce7340d5d90d87305e))

- **sdk**: Describe the HyperCore pending payload without its history
  ([`b7edba9`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/b7edba9a2a5f7cdb32df4c05910a44f5824293af))

- **sdk**: Keep the HyperCore pending flags on an unknown enum
  ([`04536b5`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/04536b536eb4f5e34ee69bbd37f35720dc6fe332))

- **sdk**: Leave the HyperCore pending state null on a wrong length
  ([`bb79bea`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/bb79beaa9805fff4410aca15b6826971c62ca0ad))

- **sdk**: Leave the HyperCore pending state null on an unknown enum
  ([`061dd80`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/061dd80a4ccb63d986d5de4ca3af7108ef76e2d8))

- **sdk**: Name the Fuse Whitelist when a block predates its deployment
  ([`d519a42`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/d519a42d101f74400f6756004a310dc164c69d89))

- **sdk**: Remove provider URLs from debug logs
  ([`c14a78e`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/c14a78efef387d015bfac98d5c413528afc68aca))

### Continuous Integration

- Note who may write the test RPC cache
  ([`b2ef8cf`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/b2ef8cf9463f61b7d6fd8b3e48d6b417f4bc7933))

### Documentation

- Drop fee synonyms from the vault info descriptions
  ([`5844952`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/5844952dcca383ea2104b25e0755f6afd314766f))

- Name the app's fee terms in AGENTS.md
  ([`5cea0e6`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/5cea0e6c1ee4e960a374c70044165fcd9689c0fa))

- **sdk**: Allow examples more than one simulation batch
  ([`925fdab`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/925fdabbd752cff95870619d6de9b71417965f2a))

- **sdk**: Call the clone preview a prediction, not deterministic
  ([`3860c4d`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/3860c4dd88ba42fc07f767ea5318c4a25a89c695))

- **sdk**: Cite the IPOR docs under ipor.io/docs in the examples
  ([`bf08b55`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/bf08b559a4ac5bc9dd6f23126f4bace1421d76d4))

- **sdk**: Cite the sources of the OWNER admin claim
  ([`660b434`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/660b4345caf9f672943d9a20f2df015c639dcb55))

- **sdk**: Correct the OWNER admin claim in the examples
  ([`5d5f4b6`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/5d5f4b69cf0e3308224159ea76da9a9fc92866a2))

- **sdk**: Explain clone ordering by the factory nonce
  ([`dbb6d1b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/dbb6d1b0b3c1af7e0bf6e63196c76a7ac037f7fd))

- **sdk**: Label the simulation-only senders in Aave and Euler
  ([`6718856`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/67188562ff02de7f8d0c26539f6acf98c007b2ee))

- **sdk**: Make the margin-leg attestation move NAV
  ([`35e0a0e`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/35e0a0e13d6b609ebf4a346f7958133dac944749))

- **sdk**: Note the request fee behind the margin-leg release check
  ([`92f3eac`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/92f3eac97cff9b2ce73c8e6d4c1a15005030d6ea))

- **sdk**: Say ALPHA also releases withdrawal requests
  ([`a1f4395`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a1f43959b7c09236f50ff3e69a0823022e4c4f63))

- **sdk**: Say FUSE_MANAGER changes the margin-leg substrates
  ([`dd1b85c`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/dd1b85c6f3c444617b15b081e4b77b7a2e24194d))

- **sdk**: Say pending_proposals verifies nothing
  ([`d952407`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/d952407e7f58ba87b1a1190657ddf6471d42273d))

- **sdk**: Say what balance_fuse_value returns
  ([`ef8f933`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ef8f933b7fe471def34eb6872656dba3065a4a8a))

- **sdk**: State the role-admin chain as a contract fact
  ([`d133c0b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/d133c0b0ece93d23a7fcf83b00898aa06a8d58c8))

- **sdk**: State the role-admin chain as a contract fact in the guide
  ([`1a7fb1a`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/1a7fb1a6acf418b5289b092216512e6e0f97445f))

- **sdk**: Use US spelling in the margin-leg example
  ([`8396d55`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/8396d5537a181f01b193eca0fc353d99491a57e8))

- **sdk**: Word the FUSE_MANAGER note once across examples
  ([`d348d91`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/d348d918ae22a545116aa5a1dcb36dbff837744c))

### Features

- **sdk**: Support Polygon in the vault tooling
  ([`f6c39e3`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/f6c39e39346749006efb0b52d6d9e09dbb6360d0))

### Testing

- Say why the Base Aave supply fuse is the pilot one
  ([`c57aab9`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/c57aab9cbba71dea6f6c048f93aa04a51e7812fe))

- **sdk**: Add pytest --rpc-cache-clear to empty the RPC cache
  ([`e1f0adb`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/e1f0adbb242a5a0cc9c6ddd21ffb78a7271488e1))

- **sdk**: Cache finalized-block RPC responses on disk
  ([`7e81c70`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/7e81c70dd0e6c43575eeece5a28c56eb1a9a0923))

- **sdk**: Check that global-address endpoints are cached
  ([`1f62803`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/1f62803415d18613ffd4c151ea27a83e25a55b50))

- **sdk**: Check the margin-leg selector against the contracts' errors
  ([`a527253`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a527253df03a64410d67d7eb33123f9571e5c928))

- **sdk**: Drop the example test that repeats an encoder test
  ([`d421b04`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/d421b04d158b9b1b9566765a8f1d8e4c775af192))

- **sdk**: Drop web3 validation middleware in RPC test fixtures
  ([`11ac523`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/11ac5234ed9eb63790073383ac4d4961415c64ca))

- **sdk**: Keep the CCIP-Read guard behind the test RPC cache
  ([`fc1805b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/fc1805b8b2d1383221606bf5d03d8a5edb354160))

- **sdk**: Keep the test RPC cache under rpc/v1/
  ([`1b12ab1`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/1b12ab13755856a2697b9ee9829940aebf45ee03))

- **sdk**: Key the RPC cache through web3's public JSON encoder
  ([`5404265`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/5404265208b9b758d23cd885a02ef2857db2325e))

- **sdk**: Let failed RPC cache lookups leave the read uncached
  ([`0bd0468`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/0bd0468b9e137e0c20d956ea1f2fe5fff87265df))

- **sdk**: Let web3 batch requests through the RPC cache
  ([`435655d`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/435655d565cbcc927a1f544a2f4c93d95b49b469))

- **sdk**: Name the selector test for what it proves
  ([`2558b9f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/2558b9f70d49c79c299070304950180aea429727))

- **sdk**: Never cache a local host written as shorthand IPv4
  ([`5c03807`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/5c038074ef3de896cd0837c6456faaf3679c1218))

- **sdk**: Never cache a local host written with a trailing dot
  ([`2b21ee1`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/2b21ee1a102da274e01672a6ede7cfc79c081690))

- **sdk**: Never cache shared-address or single-label RPC hosts
  ([`e3db7e4`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/e3db7e487f3fd481bbabe1d685ada0ab8cbfae5d))

- **sdk**: Pin the Euler V2 Base simulation tests to a fixed block
  ([`c985816`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/c98581684a1bbc306e8f961b08ed6225c91b7831))

- **sdk**: Pin the margin-leg PnL constants offline
  ([`77f66ee`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/77f66ee45f54e2f6cf8ea1247b8305e711b3a99f))

- **sdk**: Route archive_context reads through the RPC cache
  ([`903d8fd`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/903d8fd38c4b862006716e6c5bed99ea9878ad89))

- **sdk**: State the role-admin chain as a contract fact
  ([`6fe6651`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/6fe66512136ad3d7f27bbda041ecf3963998a65d))


## v4.2.0 (2026-11-05)

### Bug Fixes

- **sdk**: Harden the Fuse Whitelist check against unreadable and non-fuse entries
  ([`dbd2e55`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/dbd2e5538368b2fdf0caa5e491cdea80f05c2bef))

- **sdk**: Keep a Comet position critical when its limit or an unused feed fails
  ([`cb6661c`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/cb6661c066540aa699ec3e9f02928a63f0c34c09))

- **sdk**: Keep provider URLs and config values out of error text
  ([`276ab7b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/276ab7b95c3ea4a11b50b37c7b61d8fc11f015e9))

- **sdk**: Report Morpho and Euler debt that has no usable health as a risk
  ([`88a3c55`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/88a3c55373ce857b7f79895332ff51fde25a89da))

- **sdk**: Sanitize text read from contracts
  ([`7d692af`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/7d692af40030eba067657058efe1e58284099482))

- **sdk**: Tell agents to reuse whitelisted fuses instead of deploying copies
  ([`614ab00`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/614ab003a24bf0b21c11dbd0f5000f8eaaadf1c4))

### Documentation

- **sdk**: Add a Compound V3 Institutional USDC borrow example
  ([`5616c46`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/5616c46592ef374134e40645dc1f12cb6038ce61))

- **sdk**: Label the Compound example's simulation-only constructs
  ([`5fca364`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/5fca3643c2c77dec82354e768b031a1ef7a9762c))

- **sdk**: Name the fuse whitelist command in the guide
  ([`b17b62f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/b17b62f157aa94eecbab214d10b1274887a72fe9))

### Features

- **sdk**: Check vault and batch fuses against the on-chain Fuse Whitelist
  ([`d289d6d`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/d289d6db49d300be269967f3c58fbd501de53974))

- **sdk**: Report Compound V3 lending health
  ([`5baa9c2`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/5baa9c243b9a8f8c9986f08bce701acda5ef98ad))

- **sdk**: Support Compound V3 Institutional USDC market fuses
  ([`b01c5db`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/b01c5db8904e88ce734698f3037327e72234f676))

### Testing

- **sdk**: Drop type ignores from the redaction tests' RPC server
  ([`ffa57c1`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ffa57c1c7ea9f1341e7f8bde8a19f84f9c056d88))

- **sdk**: Keep the live preflight checks independent of the Fuse Whitelist
  ([`e9bc161`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/e9bc1618228234b8b0c6e993b003eaca58cdc6ba))

- **sdk**: Pass the live context arguments in the Fuse Whitelist preflight test
  ([`b974e08`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/b974e0864aaa9cf16786a74a4b39c268d4b7214a))


## v4.1.0 (2026-11-03)

### Bug Fixes

- **cli**: Accept a 0X prefix in address arguments
  ([`cc23ff7`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/cc23ff7be50ca760eb6adc1a245746bc93a62553))

- **cli**: Check address arguments with parse_checksum_address
  ([`4023d07`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/4023d0789ed78d1ab76ce8f44d76a98b65c366f6))

- **cli**: Print a set-provider hint that runs as shown
  ([`6dd2894`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/6dd2894693038bae57b256293a4128160f35fc02))

- **cli**: Read --block-number 0 as the latest block
  ([`8dd339f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/8dd339f0d8412389c6a473a57f119e79473e9ef6))

- **mcp**: Name the preflight sender in its parse errors
  ([`b1a6115`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/b1a61158a1f25eb9516f0e96d1a5c794ff943c65))

- **mcp**: Read block_number=0 as the latest block
  ([`320bb93`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/320bb935726d83fd7787cab9bb82430681ee6a11))

- **mcp**: Reject a wrong EIP-55 checksum in the MetaMorpho vault
  ([`02a5159`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/02a5159d727f768a40e97aad6869ff3b0356c418))

- **mcp**: Reject a wrong EIP-55 checksum in the preflight sender
  ([`4d5af23`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/4d5af236721c2cd3e9e8a0f52ed045b06039b4fa))

- **mcp**: Reject a wrong EIP-55 checksum in vault arguments
  ([`37625ec`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/37625ecb172a3478fc7fb5e522027c71c0a98dcf))

- **sdk**: Check EIP-55 in every FusionInstance address field
  ([`951f49a`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/951f49a4ccceecef4a06b8c600c12564da0c6ce5))

- **sdk**: Do not follow CCIP-Read lookups from contracts
  ([`51c8ef2`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/51c8ef25e19b9e33c8ea4317a9e1df26ad87dccd))

- **sdk**: Read the latest block's number and timestamp in one call
  ([`60a4a8f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/60a4a8f545714f1013a2f30145837b2d8ad421cb))

- **sdk**: Reject a 0X-prefixed zero address
  ([`556ee32`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/556ee329d7954ac39f2b0dff607fa2aba7ba3bdd))

- **sdk**: Reject a wrong EIP-55 checksum in the address parsers
  ([`deac726`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/deac7262bb5ccfdc0932eab8d22ed02bd66d4c3b))

- **sdk**: Report Euler V2 lending health and never drop a borrow market
  ([`1de4598`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/1de4598248b2a73d322d68359baaa74421244b2e))

- **sdk**: Stop reporting a rounding gap as a stale ERC20 cache
  ([`29ffb53`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/29ffb53377cd91308815a0d3ede18acfe640ee4a))

- **sdk**: Stop the oracle mapping at a price oracle manager delegation cycle
  ([`1470d93`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/1470d93f85f477e24a85e6a28013f4456149d128))

### Build System

- Bump aiohttp, multidict and mcp in the lock
  ([`3c266b1`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/3c266b195f3b6ae4b72bdf8e7ae5a2c165838cc1))

### Documentation

- Block 0 reads the latest block in the tools and the CLI
  ([`308ccd2`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/308ccd22cff554c3f31f1414a8e825fac8b00625))

- Keep the CCIP example's command gas inside HyperEVM's small block
  ([`5e3a093`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/5e3a093b66c79c9565f89b7c91615cb95c2e1ff7))

- **examples**: Build address literals with parse_checksum_address
  ([`c449d13`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/c449d13ab481ec9b13497bb435569d9651f5b38c))

- **sdk**: Say the HyperCore pre-hooks take no pre-hook substrates
  ([`b609593`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/b609593ebb4b05bfd2b866e6139f02321323f6a3))

- **sdk**: Wire the HyperCore example's pre-hooks with the helper
  ([`edd2776`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/edd277677da59872f5074d8dcba2b6b5cad2daa2))

### Features

- **sdk**: Add parse_checksum_address
  ([`a9a6b84`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a9a6b848e606318fc76fa82dc2c54c7d5b4a94d9))

- **sdk**: Expose the HyperCore order and price scales
  ([`b75c645`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/b75c645f95c525114e181519fe75c2348b7962b7))

- **sdk**: HyperCore pre-hook wiring
  ([`6f16ae6`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/6f16ae6cbe2d0f3298308f4592538cb06e52eab6))

- **sdk**: Read the HyperCore best bid and ask
  ([`5fda9ee`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/5fda9ee754eb8085df3f8c432ce65565c045bddf))

- **sdk**: Report the feeds behind a Morpho oracle in the oracle mapping
  ([`c692d72`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/c692d72449805ee98ae786f14d41d28e6de2c24e))

- **sdk**: Support TAC (239) in the vault tooling again
  ([`0cc00c3`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/0cc00c3e8d30f5937296ec6dc40896a4e1c766f7))

### Refactoring

- **mcp**: Share _vault_arg's input normalization
  ([`80744af`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/80744afd6d52d33ba7e8a075478083aef4048384))

- **sdk**: Decode Euler V2 and Dolomite substrates into typed values
  ([`8f4f1ad`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/8f4f1ad5045772da897a3e31d8514b32c6386610))

- **sdk**: Make HyperCorePreHookWiring.selectors a class constant
  ([`ae9bf3e`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ae9bf3e72f31fe795ef5683cd7287b40a1c83d14))

- **sdk**: Move the HyperCore pre-hook wiring to its own module
  ([`b150389`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/b1503891468fe4f54379d8ba49ce68d6b3c7e041))

- **sdk**: Name the 0x813 precompile POSITION2_PRECOMPILE
  ([`9529f22`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/9529f22e8a1517ef096fe1b4bff56dcaa8139e5a))

- **sdk**: Stop coercing HyperCorePreHookWiring's hooks
  ([`759448d`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/759448d02b3d690a5de636ee91363263e7dd0e40))

### Testing

- Share a miscased-address helper
  ([`5f769ac`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/5f769ac98160baa0fe2099b3255b0f91d2b4b223))

- **sdk**: Probe the core modules' CLI isolation in one subprocess
  ([`3fc160a`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/3fc160a5766171dc7bb471968d2740521b59d69e))


## v4.0.0 (2026-10-23)

### Bug Fixes

- **mcp**: Accept vault addresses in any 3.x spelling
  ([`18ebb0b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/18ebb0b3592d0999e5c70e261d1b60e28abc3930))

- **mcp**: Resolve the saved vault's chain from the normalized address
  ([`11d45fc`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/11d45fc2c0510d652fddf6b2a50f927e88a82add))

- **sdk**: Accept only ASCII digits in parse_amount
  ([`90ab2c5`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/90ab2c500d78bb6e916d7a9a0779484f759141c2))

- **sdk**: Accept ready scheduled operations, skip market 0 and check dependency markets in the
  preflight
  ([`4c70cc5`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/4c70cc52f07699ebbf1a7e2bf9e958f1e24eb276))

- **sdk**: Accept Roles in the role delay setter and state the transfer switch exactly
  ([`5f7b380`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/5f7b3803a106aa34475182b9ddfbe59450c68196))

- **sdk**: Always set the error of a failed simulated call
  ([`c083505`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/c083505fdd4f39e83c4cbd5827271aa114f2b6d7))

- **sdk**: Bound the amount converters to uint256 and uint8 decimals before converting
  ([`abc1af3`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/abc1af3a142a204068e600ed55bba51958f481a4))

- **sdk**: Build Call[T](...) on early 3.11 and 3.12 patch releases
  ([`d20dce8`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/d20dce8a189c4513d6a9cdd48cc79828293671a3))

- **sdk**: Build the snapshot's token batch from address-only wrappers
  ([`5b159ea`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/5b159ea620d14c2e36870bcc7d36fdcfc9d78b5b))

- **sdk**: Checksum the addresses decoded from the position events
  ([`e61acba`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/e61acba883e9b67b1e789e3b22af5d3f7283224a))

- **sdk**: Compare fuses on state kept in __slots__ too
  ([`2654610`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/26546105a7f6311d56ec3929d7593a2d22967e99))

- **sdk**: Compare fuses on their full state and move the base to core
  ([`e62b7cb`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/e62b7cbe1ef354119c9d633a98c220b853705d5b))

- **sdk**: Convert Morpho shares to assets with SharesMathLib math
  ([`1ade450`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/1ade450e26fbb5b641d45f7b750ceac601afd158))

- **sdk**: Count the rewards claim manager in the reconciliation
  ([`14337d2`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/14337d2411a65136895613f179b68d4437a876e8))

- **sdk**: Decide the totalAssets formula from the stored global market total
  ([`204c7e3`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/204c7e3899e69385991d7957a567bbea3be74fb5))

- **sdk**: Decode crosschain substrates only under market 54
  ([`a629f39`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a629f393aaf562474cdf7bf9fe6a83d6bae03e57))

- **sdk**: Decode every verifiable market and gate the registry's completeness
  ([`215fa62`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/215fa62dfafa10e4bff3de28707839845b71236e))

- **sdk**: Decode HyperCore logs under the ExternalState contract
  ([`8ba582f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/8ba582f967ebcf5e884404a80cb14a02cd20ceac))

- **sdk**: Decode the newly registered markets strictly
  ([`55d5c02`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/55d5c0280af4e9d590a0c8fea53f263dc0146346))

- **sdk**: Denominate the supply cap and vault transfers in shares
  ([`ddae05e`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ddae05e1aac355a628cd1c53f5a949748c485260))

- **sdk**: Fail closed when a lending validation input cannot be read
  ([`6add890`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/6add890d50052a9e90b524477bf3237ad94ca629))

- **sdk**: Find fuse slot storage from the member descriptors
  ([`546577b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/546577be976dafb8625fb1ebb5f6d6384c69bd4f))

- **sdk**: Freeze simulation result records
  ([`65a5310`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/65a53103eff8390c011d6263dd8603d72038827c))

- **sdk**: Keep cached registries read-only and download each one once
  ([`0ff4f86`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/0ff4f86db037784d4fd11ad56de9c52740b7d95a))

- **sdk**: Keep the hub's block tag when pinning the lane snapshot
  ([`fc75f6b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/fc75f6b898592c7137ac49466a74a6af487564ec))

- **sdk**: Key the on-disk caches by the lowercased address
  ([`4d8fc35`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/4d8fc3539ee01f21580fe828a0f64868d84b2f71))

- **sdk**: Limit requests at the provider call and count batches
  ([`7dc517e`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/7dc517e8b9a0b695fe4710b240ec6b82c40668eb))

- **sdk**: List every subpackage-defined export in its __all__
  ([`3622af1`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/3622af10652ff2c1717141b779cfdcb9a045120e))

- **sdk**: Make the MCP validation output the builder's document key for key
  ([`acd884f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/acd884f3693ca00ad0252a71161ef442888f061c))

- **sdk**: Name contracts only through the context's cache
  ([`8f348d5`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/8f348d5c9e9821670126a865975baab9937c8a49))

- **sdk**: Name every type argument in the SDK's signatures
  ([`ce57f4d`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ce57f4d82b9841b75cc7cdc7547cadd197d95a50))

- **sdk**: Name the contract error only for limits above 100%
  ([`057843c`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/057843ca051cabfd684286a0ca2b6358340a5fc4))

- **sdk**: Name the swapper revision in the missing min_amount_out error
  ([`7636304`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/7636304e1ecf98933673362a1f0faf2191a91d65))

- **sdk**: Never follow market 0 in the preflight's dependency walk
  ([`333890f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/333890f18de05776801faa13bec2a027e1bd7cc2))

- **sdk**: Parse addresses and hashes strictly and take build_vault_info_json's chain by keyword
  ([`ba10851`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ba10851890e37a9b70010b7ea83885307188a877))

- **sdk**: Parse the remaining Morpho API addresses and validate vault_add first
  ([`c4fa577`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/c4fa5778090fb7381f6b94caf16f3ddd4889ce1c))

- **sdk**: Pin the call plan to the block the context names and describe manager calls exactly
  ([`032bd88`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/032bd8861e5e82f438d4d1965cb7166199e6fcb9))

- **sdk**: Pin the lane hub snapshot and type proposal timestamps
  ([`67b1984`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/67b1984823eef67e6c1bfcbcffa7d45f034297b9))

- **sdk**: Pin the preflight to the block the context names and keep optional batch reads None for
  named decode errors
  ([`ce9180f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ce9180f0c81bce10e3986a7aa5d1dbd7b0a7483d))

- **sdk**: Publish simulation observations only from a complete run
  ([`40fd727`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/40fd727df0cdee11174fc135b01d427ac4040e16))

- **sdk**: Read both HyperCorePendingReader builds and default to the ipor-abi one
  ([`69ccaf8`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/69ccaf8bf7669cc976a28c4e4ba841bb66190f9f))

- **sdk**: Read each slot through its declaring class's descriptor
  ([`6885c70`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/6885c70761ab00f3a016184dbe7a6648ae0b1a52))

- **sdk**: Read the pending-request time and bytecode at the pinned block
  ([`6e3d8f0`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/6e3d8f0755659c506da6b090b547108aa4b2ecc6))

- **sdk**: Recognise only Call.decode's own translation as a failed optional read
  ([`1b65d5a`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/1b65d5abc59f39b166ce9329c3868e074fde19c0))

- **sdk**: Reconcile against the vault's own totalAssets formula
  ([`0ced874`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/0ced874d62b889e6f4f2d3bdb12f7b4dc31949e9))

- **sdk**: Refuse a CCIP lane to a spoke the executor has no route to
  ([`9ce70ec`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/9ce70ecb992f7ff4a822902330d832c00f503cc9))

- **sdk**: Refuse the old 0 sentinel for chain and block instead of reading genesis
  ([`ac4ac24`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ac4ac245b0c448f408eb720f3fbe005178c1c907))

- **sdk**: Reject an indexer answer without a CCV array
  ([`a12f92d`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a12f92d5c10e9b817c08b351f573521d8d507d36))

- **sdk**: Reject chain 0 in set-provider and word the chain error for every config
  ([`bbfe416`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/bbfe416d1275e0dd50d8c9f67210bf40724b4b73))

- **sdk**: Render canonical Morpho ids once and match API ids in any spelling
  ([`5d7785f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/5d7785f25dba96635b51b4f15a4dd2e40a5df7a9))

- **sdk**: Report substrates the unpriceable-token check could not cover
  ([`56221be`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/56221be288dd0c1b901f17dbbb48fbe5f9fbfb23))

- **sdk**: Require a call status in eth_simulateV1 results
  ([`837c8f1`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/837c8f10a470424b47edf238c9431f3d6c30f1f3))

- **sdk**: Require a positive chain on the market tools
  ([`ee01e3d`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ee01e3d9193727ede0b71e21ef8cb4e7a0237181))

- **sdk**: Require certifi>=2026.10.19 (eMudhra CA compromise)
  ([`f0a1281`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/f0a1281506d6abd8840cc90d8cee4497b52c9360))

- **sdk**: Resolve the legacy rewards manager getter and keep an unknown balance unknown
  ([`dbb2fa9`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/dbb2fa9be23a9bdc8db185c8bf10170fcbbde395))

- **sdk**: Send ready operations directly, refuse manager-targeted plans and pin the plan's block
  ([`fffde9c`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/fffde9c52e79bd32709f5ab1e683c77caa539f40))

- **sdk**: Take market limits as WAD shares of total assets
  ([`bbaf532`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/bbaf5323146e5e558bfb02395684678a2870bc77))

- **sdk**: Take the simulator label by keyword everywhere
  ([`f3064e9`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/f3064e9eb69cd5d429aff13a56dca815883c1d55))

- **sdk**: Type the crosschain getters whose results feed the typed writes
  ([`f460a38`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/f460a387dbdd40f93426269e56c3e64ba82e083e))

### Build System

- Declare requests and eth-account as direct dependencies
  ([`7688a1f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/7688a1fcc56184564b4263d87d6ec67138c91bde))

### Chores

- Drop references to other repositories from comments
  ([`908c588`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/908c588fbb9f406b15847326c30d2a5de0b73fe8))

- Drop two leftover lint comments from SDK signatures
  ([`8b0b842`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/8b0b842231a442ac6b4d1d9550ea46c44ca22036))

### Code Style

- Format FusionInstance.from_dict
  ([`6e25f9b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/6e25f9be37863035d4d290d140c8cb05de6d39a2))

### Continuous Integration

- Check commits and PRs for internal references
  ([`da7231f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/da7231f04aef00f68fb7b449b315e9d085201adb))

- Check staged lines locally and ignore the commit -v diff
  ([`3759ee2`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/3759ee24e1f8cdcb3614f854ae0772fc94e04bb6))

- Fail closed on bad leak patterns and keep dev runs independent
  ([`d95cab5`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/d95cab5ff115be5d22ce4b4111c2c813e5c8bbe4))

- Lint commit subjects and the PR title
  ([`ab395c9`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ab395c9768088ddbdbb1f2d5ee70512a258c3ee6))

- Name coverage artifacts per job and probe historical state before live tests
  ([`30510d7`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/30510d744df240455496b33fb4fdc81be5907277))

- Publish a dev build of the next version on every push to main
  ([`42c03d9`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/42c03d9fe0ea02b5b014eea835697120fa4f101f))

- Publish dev builds through release.yml
  ([`754de7a`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/754de7ab9b5f0e26a3da2982bb2e7714f39e0249))

- Run offline on every supported Python and fail live checks that skip
  ([`b062724`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/b062724c6e58442de0607bdbf43a91026f7687f4))

- Type-check before publishing a release or dev build
  ([`fbf9676`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/fbf9676240309d5f6308ac7250c15331973752ab))

- Verify the commit range with one revision per call
  ([`8569b6c`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/8569b6c63d2ffd89d371eab54c4737030822eafb))

### Documentation

- Correct the AGENTS.md and README statements that drifted from the code
  ([`f7a7a73`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/f7a7a73a6a714dbbc2b6471ebd7198fc56b25407))

- Decode each action with its own class and state the decoder's limits
  ([`bb18e12`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/bb18e1222fad70d4e8bca96eaa995c4226d92785))

- Describe the ExternalState custodian marker in the README
  ([`b6cffa5`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/b6cffa5c0cd0bf416a631bd7ebb91321066670fe))

- Describe the full scope of the redemption lock getter
  ([`51ec303`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/51ec30369e0a416e3005257ed3c20f6689bb5d0c))

- Describe the live-test prerequisites and the POC market id exactly
  ([`f0a4c9d`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/f0a4c9d4bea8d0b4f145e212ef6c9ce599a44f40))

- Describe the Morpho share conversion change precisely
  ([`aa6d6a5`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/aa6d6a5a5d1855a05886f4f7466b89dd40564df3))

- Describe the preview packages by the official deployment, not the pilot
  ([`00c4cca`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/00c4cca96f975536c5e71f1812583aab8b71cd8a))

- Describe the preview packages by their official deployment everywhere
  ([`dc48f24`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/dc48f2439e1cfe37203130632259580d5b28fe4c))

- Document context-free wrappers and the 4.0 migration
  ([`cbe535c`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/cbe535cca7a5702b41f845e545dffcd98144c6eb))

- Make conventional commit subjects mandatory in AGENTS.md
  ([`94a3879`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/94a3879b07ebc27be2c7a990bb9c368986508bcb))

- Make the factory table test complete and date the factory impl note
  ([`0af4f31`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/0af4f317ac0291425b84643b946040c2802da769))

- Put imports and the simulator first in the 4.0 migration
  ([`3f4c91c`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/3f4c91cf4f7ed158548f082d64c89d48a3dfeff2))

- Qualify the MCP outputSchema migration note
  ([`bc611e5`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/bc611e5d0d575731c5b41031d46b6c45aad50dd2))

- Reconcile MIGRATION_4, README and AGENTS with the released crosschain and HyperCore code
  ([`e451143`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/e4511433e1bf4a11ef6e1b988075b50d54a5118a))

- Require updating examples superseded by SDK changes
  ([`0bc93eb`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/0bc93ebcd3160e48515403c1bbb454df34680786))

- Restore the reconciliation bullet the merge cut
  ([`498808d`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/498808d203305ea4aeabce0394e0e72bceebea59))

- Say which commit footers actually reach the release notes
  ([`37bf3c6`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/37bf3c65166f45ed0f9b0d6161ee6912e0391197))

- Separate deployed factories from validated tooling in the factory table
  ([`95f7adf`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/95f7adfdb1ed144bf3154c528e73ea37f1dac6e0))

- Separate executor discovery from fuse discovery in the POC note
  ([`aacf64b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/aacf64b8d401dab439f89d3ee5185d862286ae7e))

- State that the preview packages keep no backward compatibility
  ([`a4d52dc`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a4d52dc3abd87dd6e50345e13524d085b64af253))

- State the batch cost and failure scope of the position reads exactly
  ([`7656f44`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/7656f447f1fc8659eab7d929a9b2410108428de3))

- **sdk**: Add a crosschain CCIP example on the released contracts
  ([`287adf7`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/287adf78620742f3975c5cf74fd9c23627cac745))

- **sdk**: Add a HyperCore example on the official deployment
  ([`9f31dde`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/9f31dde3f59f79f7751a08e11b4e7d6c81c21463))

- **sdk**: Cite ipor-abi addresses.json for the crosschain example
  ([`ad6de09`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ad6de097ecf307cdf8200aa7652eef221f08e751))

- **sdk**: Correct the 4.0 guide's import paths and compatibility claims
  ([`469e036`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/469e036eab60d531db3ebeaa6e4c5d08a8710674))

- **sdk**: Correct the 4.0 migration guide for untyped callers and missing helpers
  ([`e3c7f4e`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/e3c7f4e0b40a1f30b8aef6e20761602d2f0fa8a1))

- **sdk**: Correct the Morpho allocator and unpriceable-token migration notes
  ([`ec0377a`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ec0377a1b45bca49cef5ad8815411532ca3a9be5))

- **sdk**: Describe HyperCore by the released contracts only
  ([`aff29b9`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/aff29b9c3f8401a5b320deb51682d373039ab34c))

- **sdk**: Describe the event decoder module rename precisely
  ([`df0d252`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/df0d252db6189af0f6831b34ee2334cba8985d24))

- **sdk**: Describe which incomplete Morpho API answers raise KeyError
  ([`94813da`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/94813dabe676e662c58e322299e94584fe4aab73))

- **sdk**: Drop an issue-tracker key from a storage slot comment
  ([`e23c500`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/e23c500c50f775b5ecdcb33c1645ebe4aae519f4))

- **sdk**: Drop the earlier crosschain deployment recipe from the README
  ([`8a30841`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/8a3084110a37ec540661af3368439d5fabee3d3b))

- **sdk**: Lead the 4.0 migration with a start-here checklist
  ([`e4728da`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/e4728daa12c17a0aad5b7943cd160459cadcc4a6))

- **sdk**: Point build_oracle_mapping callers at ctx.at_block
  ([`db77095`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/db77095563507182c24e243ec64db82606740115))

- **sdk**: Scope metadata=False to the display metadata
  ([`71b0c34`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/71b0c34161200e22bb9b54826eb1b8afb3edff78))

- **sdk**: Ship a 4.0 migration guide and complete the breaking-change notes
  ([`2a80770`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/2a8077056cd89d6e1404ab63a76c1c061b9ae4b0))

- **sdk**: Spell out HyperCore id semantics and the constructor migrations
  ([`122f6dc`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/122f6dcba85a1ff048fd0c5d95465764d26fed13))

- **sdk**: State the earlier-build HyperCore read limit
  ([`68c8bcb`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/68c8bcbdf87f26d42b10789ad3651fe1986b377e))

- **sdk**: State the strict input contract in the role parser docstrings
  ([`dbed986`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/dbed98613b211251314755310987ed2a4bd19fcb))

- **sdk**: Take live clone addresses from the receipt in both examples
  ([`755ede2`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/755ede27387585b7d8452c59e67a3c4608875ed0))

### Features

- **sdk**: Bound the RPC requests a context keeps in flight
  ([`1db299b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/1db299bc0a0dc9545a05e45b869586713c6d2787))

- **sdk**: Declare the public API and export it from the top level
  ([`9517382`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/95173821f583ac3c77cc8418fe3eb2facf24b2f2))

- **sdk**: Decode execute calldata and fuse actions back into the calls their fuses encode
  ([`2a98348`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/2a983483c9165877dd19272b15b9323fbffd7fb7))

- **sdk**: Decode the IPOR Fusion contracts' custom errors by name
  ([`a1dbd4c`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a1dbd4c8a76ff3d91aa9238787643a4fd01ad574))

- **sdk**: Encode the UniversalTokenSwapperFuse tokensToReturn revision
  ([`babc5f3`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/babc5f384109c72a79b6b6da0471e2e7b5173ffd))

- **sdk**: Export every type public signatures use and a shareable InFlightLimit
  ([`b6171d6`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/b6171d6fbc53579dfb68084b6c7b5b6c1bfddfcb))

- **sdk**: Follow the released crosschain contracts
  ([`495f20f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/495f20faad1d112043696ae5642e48d4f7e7ec13))

- **sdk**: Follow the released HyperCore contracts
  ([`0e045bb`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/0e045bb5973fd02ccadecc9b92b1c777d02467c0))

- **sdk**: Make the simulator's vault optional and parse stored factory instances
  ([`71e605e`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/71e605e9cbc06726fb46321077d45aad54af0559))

- **sdk**: Parse and format token amounts and shares exactly at the boundary
  ([`682fc17`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/682fc177bb4beb43cfca41bea39bce4ae557f97e))

- **sdk**: Plan, schedule, execute and cancel timelocked AccessManager operations
  ([`159c287`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/159c287e6af9e20669ae85f48324ec32aee41bf5))

- **sdk**: Preflight an execute batch as its sender would send it, with fusion vault preflight and
  an MCP tool
  ([`c936764`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/c936764ad715ce44f7d5f0fb9e43327e0ae5b2a6))

- **sdk**: Read both ExternalState executor builds through one custodian marker
  ([`7d86589`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/7d86589e3c48c33b8235013ef2e8e56f1f29d1b1))

- **sdk**: Read canCall, isTargetClosed and getAccountLockTime from the AccessManager
  ([`7ba10f7`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/7ba10f714d8fc32b3ebe065c4645a5cead8b5025))

- **sdk**: Read IPOR Fusion addresses by name from the ipor-abi registry, with fusion address
  commands and MCP tools
  ([`3d0fd60`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/3d0fd609cf32455df6b029b5ff3b3b6106352098))

- **sdk**: Read whether an ExternalState custodian marker is a timestamp or a confirm count
  ([`064f3f3`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/064f3f323b0fe61ac072c80f535ddd75d752799f))

- **sdk**: Support Ink and Robinhood in the vault tooling
  ([`3d3d48f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/3d3d48f75d26a88c5aa18a1f84164fd7eb30539a))

- **sdk**: Wrap the governance, fee, rewards, withdraw and context manager functions the SDK lacked
  ([`627efcf`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/627efcfe7642560f60c894c159be7dade1a3a41c))

### Performance Improvements

- **sdk**: Batch the snapshot's token metadata and probe the oracle once
  ([`dec8d16`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/dec8d1610b1dab36dee71dea1c4cf3ee33f5b1af))

- **sdk**: Read the Morpho and Aave V3 position breakdowns in batches across substrates
  ([`2732a47`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/2732a47c482f5a7f96b8d5a1745cf074756d9a70))

### Refactoring

- Keep the readiness report's factory owner as decoded
  ([`57ad4ad`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/57ad4adfb40b4d97568ac6bc14da83ee1ae51d01))

- Type the crosschain readiness script without Any
  ([`b8db008`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/b8db008b9a41be9138a00a8b91acab4c8662378f))

- **cli**: Split vault_cmd.py into commands, options and views
  ([`a9f54eb`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a9f54eb5a946008bbf23fb8cf5bec3e22b66e0c6))

- **sdk**: Apply the error model SDK-wide
  ([`1624710`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/16247100b3c7735731ca824db117497b19f75941))

- **sdk**: Build context-free wrappers and execute Calls on an explicit context
  ([`1b8744f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/1b8744f1cc1493abbea918eb8ce5c3ddc19c1e0a))

- **sdk**: Build offline wrappers through their constructors and give fuses value equality
  ([`e8cdd83`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/e8cdd83506f7e49e62e71346e488eca06350549e))

- **sdk**: Discriminated ExternalState and HyperCore events
  ([`9ec7d10`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/9ec7d108724c0e843223e1146ef0b6c68d8452a8))

- **sdk**: Export the preview features only from their subpackages
  ([`5ed6f2e`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/5ed6f2ef112314df90a86575640e83028049d1b7))

- **sdk**: Give Morpho Blue market ids one canonical spelling
  ([`25773f2`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/25773f2c3297aac66e5777a159dbdd055946f93c))

- **sdk**: Give the CLI commands and MCP tools the same arguments
  ([`87a162e`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/87a162e6bcb63af9736e467338d6f9781b95c538))

- **sdk**: Hold every public id and address to its nominal type
  ([`8536059`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/8536059dfb748af28b3952c0865d6e4e9bbe11bd))

- **sdk**: Inject a chain-keyed contract cache through Web3Context
  ([`83f6dc3`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/83f6dc3ace41290c9f1034b0a977f3f21a6eea09))

- **sdk**: Inline find_balance_proposed's no-match helpers
  ([`968be50`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/968be50d039f34a4d59c10710cb3176c1229df3e))

- **sdk**: Keep crosschain ERC4626 destinations generic and type reward fuses
  ([`6b804ea`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/6b804ea0addd6da4e9e0beb49627cd67c1eab0c0))

- **sdk**: Keep nominal types and keyword options across wrappers and readers
  ([`bae2fe9`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/bae2fe9299ae6ca2f7261632cf3e9803d300fe85))

- **sdk**: Key the chain registry by ChainId and drop deprecated aliases
  ([`206c320`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/206c320361cc840f05485bd8d6cfa88ea6b1b93c))

- **sdk**: Move FuseAction and the zero-address helpers below fuses
  ([`f68498d`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/f68498d97e73d53103d7b4cbfbf5187dc17dbec9))

- **sdk**: Move the crosschain fuse encoders into ipor_fusion.crosschain.fuses
  ([`ddadb6c`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ddadb6c9bedeae96413f10d595a3a1a04d6e0386))

- **sdk**: Move the remaining preview constants and ids to their subpackages
  ([`b3684c6`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/b3684c6e163dbc5d84033ae40dfdb05e9dd8e4d1))

- **sdk**: Name the oracle keyword of fetch_unpriceable_priced_tokens `price_oracle`
  ([`57ad96d`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/57ad96d2307893bc5de55349fd4c4dd0012c341c))

- **sdk**: One error model rooted at IporFusionError
  ([`00e30fc`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/00e30fc8db3d673be845432caca961f57a07b14e))

- **sdk**: Parse external addresses into ChecksumAddress at the boundary
  ([`024be20`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/024be209f83f92d733a1ba2606f44b7dd9d66228))

- **sdk**: Publish one vault validate document from the CLI and MCP
  ([`231820f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/231820f48d2c804f37655d7e3e44c6002390a74f))

- **sdk**: Re-export FeeData and WithdrawManagerData explicitly from vault_data
  ([`91667a4`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/91667a46522b9243ecae571ac9c76c3e0d284b16))

- **sdk**: Read ERC20 symbols only with snapshot metadata, name vault params `vault`
  ([`09ca374`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/09ca374adfa89ad0bcde1b20edae93fe4611e2da))

- **sdk**: Read the vault as one pinned snapshot and render from it
  ([`3d11b88`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/3d11b88241b3520be89272890c38d2676391eefd))

- **sdk**: Remove ExternalStateExecutor.mark_nav and NavMark
  ([`8dd8bb9`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/8dd8bb9ce19828d57fa2ad74d771da9a4c45eadf))

- **sdk**: Remove the remaining Any from the public surface
  ([`2bd66b7`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/2bd66b7a9c384a9d0d581e98da2e89c55c19ba80))

- **sdk**: Report Morpho numeric overflow as MorphoApiError and scope the error rule
  ([`94b07e1`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/94b07e1d0ef82bcabdc2d65f85581b1b9b5d8454))

- **sdk**: Return LayerZeroEid from eid_of
  ([`f7ddd99`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/f7ddd9982bad81e9f3dddbcc8c3d371b2ab22b51))

- **sdk**: Split build_vault_info_json and _print_vault_info into section helpers
  ([`7f6bafc`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/7f6bafc87aaf3e813076ab06ac387f4023aa8a39))

- **sdk**: Split the oracle mapping into reader, nodes and resolution modules
  ([`dc5df67`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/dc5df675b670b0a2556c68a1b0d6fd12d83c31b3))

- **sdk**: Split the vault read into batch, manager and position modules
  ([`aafad21`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/aafad21c2846d12a1ed8c3ca54e4bba2b9b8cc11))

- **sdk**: Stop the receipt decoders hiding their modules
  ([`7aaa9ba`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/7aaa9babbd7bdae48bba22172fa3c841cb222013))

- **sdk**: Take the transaction hash as a TxHash in get_revert_reason
  ([`64fd0cf`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/64fd0cfaba7ee897c70a48b68874887ace8a5d48))

- **sdk**: Type chain and market ids in the public API as ChainId and MarketId
  ([`f0ec6b5`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/f0ec6b56cd1851ca106cde1106d7c34a5d4e6d19))

- **sdk**: Type chain and role ids in the CLI, MCP and readers as ChainId and RoleId
  ([`2f66173`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/2f6617303600eda3be6d3b3f8178241833adc256))

- **sdk**: Type crosschain ids as nominal types
  ([`d1bec7e`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/d1bec7ee048201d422e2971bd60b3e93e1036b8b))

- **sdk**: Type crosschain, external-state and reader units
  ([`402d020`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/402d0208ce72d2904faafcae665beb47a3a6c4a8))

- **sdk**: Type HyperCore, external-state and transaction ids
  ([`0cd6e17`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/0cd6e170bf323294532923ce5cce615080d5c6bf))

- **sdk**: Type lane times, reconciliation amounts and factory decimals
  ([`15027e0`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/15027e06df43be96cfb7d73f4acf08d135018aa5))

- **sdk**: Type Plasma Vault, fuse and access-manager addresses by role
  ([`7331f79`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/7331f798aee4b16bc713f831c3da99cd2d31507d))

- **sdk**: Type SDK address parameters as HexAddress and ChecksumAddress
  ([`d71f2fd`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/d71f2fdbcb0726d710fab36aafb283c4bf287abf))

- **sdk**: Type the ERC4626 conversion and Aave V4 oracle decimals
  ([`606f029`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/606f029d07d99268a8d846454de3f1388c20672d))

- **sdk**: Type the explorer's supported chains as ChainId
  ([`afaabe9`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/afaabe9a657f0e508f6e390af3fde4eca4a62ac3))

- **sdk**: Type the remaining vault addresses and replace HexStr casts with parsers
  ([`f704a9e`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/f704a9eeedb374e49bd8220c6dd45eefffcdf86e))

- **sdk**: Type the vault snapshot's amounts, shares, decimals and times
  ([`65b9dd7`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/65b9dd73933d6b856f4d0db544d168551f5589ca))

- **sdk**: Type transactions, LayerZero endpoint ids and the zero address
  ([`b54f663`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/b54f66350075435314f15cce36ce9aa3faacdda5))

- **sdk**: Typed event args and oracle-mapping documents
  ([`7ff418c`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/7ff418ccbf7ba93215e8af7bf5bea2ae5ab74e19))

- **sdk**: Typed JSON documents and parsing boundaries
  ([`922fd34`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/922fd34d9069498c22e637d1c1162ba87b7e78bd))

- **sdk**: Typed multicall batches and simulation observations
  ([`6eb6833`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/6eb6833a3611e41eac50c7e553ebf07106bbae09))

- **sdk**: Use IporFusionMarkets members as MarketId directly
  ([`edfdb52`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/edfdb5273e419dee683539658182d301e04c7ea8))

### Testing

- **sdk**: Add the new error exports to the public API snapshot
  ([`1e12f01`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/1e12f017533f5f33c37ff818f5ff55a75b65e94c))

- **sdk**: Build the decode-error call from a checksum address
  ([`ada5d90`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ada5d905c741eabfbc82871985389e6568f50419))

- **sdk**: Check the patched config loader's signature
  ([`1563a41`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/1563a416eda9d1efb042268a05950b5a0e863346))

- **sdk**: Drop the earlier market-55 vault cycle for the official example
  ([`708bc8d`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/708bc8d50cc2708afe710acb60613be5fb7f5869))

- **sdk**: Drop the needless type ignore in the float rejection test
  ([`1e7583b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/1e7583bfbe40528ca53d85abce28a0baf3b6ea92))

- **sdk**: Enumerate oracle source types from their defining module
  ([`442c15d`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/442c15dd882f9e2b77bd30434dc0f01d997351c3))

- **sdk**: Expect the decoded names in the live revert assertions
  ([`c2bfc05`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/c2bfc05ea8581caecd3db9a71c2ee03e2b8bcdcf))

- **sdk**: Force overlapping registry misses and an expired failed refresh
  ([`7fc0cea`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/7fc0cea4a06b967cab43796425bd109fcec4869c))

- **sdk**: Hold preview-module names out of every stable package
  ([`75dda78`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/75dda78ff3c083d54687b1e02549653631045a6f))

- **sdk**: Mirror the ExternalState events of both published builds and list the new exports
  ([`ca3c6ae`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ca3c6ae48e6a4c8c6f4037fbdd3a1f8c26cc8b91))

- **sdk**: Pin context-free API misuse as typed-client negatives
  ([`ab9a03e`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ab9a03eb645847beef68ed2964b27489a62ad775))

- **sdk**: Pin that a registered HyperCore topic needs its 0x prefix
  ([`1520e19`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/1520e190800feba488e143391d347a17f6ddfdc7))

- **sdk**: Pin the CLI and MCP JSON documents in golden files
  ([`3dc6a74`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/3dc6a7475b869ca5e3d261d8a7975d5955db7a69))

- **sdk**: Pin the uncovered-substrate path through the snapshot to the verdict
  ([`ff27e0f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ff27e0f8f07ab2d777cf915f4b57aae5f1c74179))

- **sdk**: Pin vault info end to end over a fake JSON-RPC chain
  ([`88e1bdf`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/88e1bdf66c1e942e97751a3fe08164c291c01f8e))

- **sdk**: Resolve relative imports in the crosschain layering import graph
  ([`2afb5e6`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/2afb5e6da7a75f8534fcf7c13ff9e02364c12a92))

- **sdk**: Walk generic origins and callback parameters for type reachability
  ([`c16ce1f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/c16ce1fd6baf028476c8d52bd44b19a6379fd3d9))

- **sdk**: Write through a cast instead of a type ignore
  ([`f1890bc`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/f1890bc232fa54a9be178fcc8ea3f2385ff46c0e))

### Breaking Changes

- **sdk**: The vault validate document lists every check in findings (the CLI criticals / warnings /
  ok and the MCP criticals / warnings / passed lists are gone), carries the ERC20 holdings under
  erc20 (CLI erc20_balances is erc20.tokens), and the MCP tool's reconciliation, lending health and
  amounts take the vault info shapes (delta.percent, separator-formatted amounts) and gain
  block_timestamp.


## v3.16.0 (2026-10-14)

### Features

- **sdk**: Pin transaction builds to a block and simulate built transactions as is
  ([`858d840`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/858d8402c5c440a35d3b9c9cf53667123767acde))


## v3.15.1 (2026-10-13)

### Bug Fixes

- **sdk**: Drop TAC (239) from the supported chains
  ([`1c5ebd2`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/1c5ebd2a735ca02d181c701fad63867ee0984319))


## v3.15.0 (2026-10-13)

### Features

- **sdk**: Support TAC (239) in the vault tooling
  ([`d6fcf2c`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/d6fcf2c43661fedfeb9bb5ceff3a8c14a0b7187b))


## v3.14.1 (2026-10-13)

### Bug Fixes

- **sdk**: Treat revm-style revert errors from eth_call as ContractLogicError
  ([`089d1d7`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/089d1d7914d38dd3a7e7158ed2a3ad2aa38c7dd6))


## v3.14.0 (2026-10-13)

### Features

- **sdk**: Answer get_logs from an optional LogSource
  ([`4b10952`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/4b10952df1efdb99a0f7bb555ce91465715cf18b))


## v3.13.0 (2026-10-12)

### Bug Fixes

- **cli**: List a near-liquidation lending position among the criticals
  ([`8d57497`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/8d57497c20ea17b497f30cb2524ba7ea30678852))

### Documentation

- List vault_validate among the hosted server's tools
  ([`a04b037`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a04b037c66388418533b40a0ecbbe7df22ca3063))

### Features

- **mcp**: Vault_validate tool, the MCP twin of fusion vault validate
  ([`396305f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/396305f951acad67cc05580bdcbbe55267297283))

- **sdk**: Public Morpho API client and market JSON builders
  ([`55834a0`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/55834a02b0be5fef7f2858fe00fbf77a6329fc09))

- **sdk**: Public vault read and vault-info JSON API
  ([`44122aa`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/44122aad0435854aefc0526f3407f3d6d99fab5b))

### Testing

- **sdk**: The MCP server loads only the CLI config from the CLI layer
  ([`78201ba`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/78201bacd5ac676906e2fe5cd6cc04efcf21d75d))

### Additional Release Information

- **sdk**: Ipor_fusion.cli.morpho_api moved to ipor_fusion.morpho_api; cli.market_cmd._build_json
  and _meta_morpho_json are now ipor_fusion.market_info.build_morpho_blue_market_json and
  build_meta_morpho_json.


## v3.12.0 (2026-10-12)

### Features

- **sdk**: Public vault validation API and fusion vault validate
  ([`534d1df`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/534d1dff528a60a35ffec992a03a2b4adb59c161))

### Testing

- **cli**: Pin fusion vault info text and JSON output on recorded fixtures
  ([`8b879f9`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/8b879f964cbe04bf7225e5eead5e5bce66a1a106))


## v3.11.2 (2026-10-12)

### Bug Fixes

- **sdk**: Read blocks whose extraData exceeds 32 bytes
  ([`317e9b7`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/317e9b7839fcc1226182151d616010af4bb931ce))

- **sdk**: The ExternalState decoder normalizes raw JSON-RPC and indexer input and rejects coercions
  ([`827f560`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/827f560fbacc34e7a5de21432a5645adfc55f7e9))

### Testing

- **sdk**: The full raw JSON-RPC log and the unlisted hex topic regressions
  ([`1305888`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/13058881797711a7bbdd57720de87d533032503f))


## v3.11.1 (2026-10-12)

### Bug Fixes

- **sdk**: Decode getAssetPrice of the pre-audit PriceOracleMiddleware
  ([`4002a96`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/4002a960ddebb5eec4120f3a12a3f4cf0263e028))

### Features

- **sdk**: Decode the ExternalState events the vault emits
  ([`b1eac06`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/b1eac06a391bf6da45a0fc6805f9883c809bfd34))


## v3.11.0 (2026-10-09)

### Bug Fixes

- **cli**: Resolve the price oracle of vaults that predate getPriceOracleMiddleware
  ([`6351781`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/635178151b0d0f0183a4a50f75276768471b2712))

- **sdk**: Page eth_getLogs scans within provider limits instead of one call from block 0
  ([`5be5d19`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/5be5d19a86d96805d62a9d3f8382a25e41d9ba45))

- **sdk**: Read balance fuses and the withdraw manager from vault storage
  ([`d081e43`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/d081e43144be51ea4f9482fc70a403d2c5f91d23))

### Features

- **sdk**: Support Unichain, Plasma, Avalanche, Katana and Monad in the vault tooling
  ([`cdac61e`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/cdac61e69b42f1caec280df9600ccf2eb221760a))


## v3.10.2 (2026-10-09)

### Features

- **sdk**: Report Aave V4 lending health per Spoke
  ([`fde42da`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/fde42da8ae0cf7d68a856f1354c4fbf152f3dfa1))


## v3.10.1 (2026-10-09)

### Bug Fixes

- **cli**: Fetch vaults that predate getMarketSubstrates
  ([`0b28bd0`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/0b28bd01a61d9ceb632836cc996ae2c6d0c8ee69))

- **sdk**: Resolve the external-state snapshot's block with its meaning and reject oversized storage
  words
  ([`a6b54cd`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a6b54cdf12661a54e513db4888cb684d170099e8))


## v3.10.0 (2026-10-09)

### Bug Fixes

- **cli**: Decode Silo V2 getSilos() pair as one tuple
  ([`ab3e0f3`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ab3e0f3c73d075deb178c128ea10811c715dcfe2))

- **cli**: Report unpriceable tokens the vault does not hold as warnings
  ([`4d31304`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/4d3130482ba555587f5ba0b19c9b8c25937b29e5))

- **mcp**: Default server_info preview_features to the package's list
  ([`4e04e68`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/4e04e68b097504464c1eb729e293d7beda99f482))

- **sdk**: Size the composed example's Core sends and REDEEM the way the fuses and the planner do
  ([`dad89f2`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/dad89f2e8dc1f127f315fa106500d90ce7892193))

### Documentation

- **sdk**: Name the SendCap in the example's dex-to-spot skip
  ([`5883cca`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/5883ccab7be4ee9db519a6125e4ce236bc54d56d))

### Features

- **sdk**: Add the composed HyperCore flow example
  ([`abc223a`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/abc223a0cf986de4b002a4f596eddc7d68d4ed13))

- **sdk**: Additive CCIP update_vaults
  ([`daab510`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/daab510a6f623dfcef0a20527eda4b4e0087b6b8))

- **sdk**: Read the external-state market's vault state and the executor's live aggregate
  ([`13a0d59`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/13a0d592bc972f50381d2412110ca08604e7325a))

- **sdk**: State that crosschain and HyperCore are preview, not production
  ([`9c2ef06`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/9c2ef065adc12b1303b5942203ab68437fbcb853))

### Testing

- **sdk**: Narrow the snapshot decoder before calling it (pyright)
  ([`2dc41e8`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/2dc41e838a1fb84602cbf90920fff4366a1a55b7))


## v3.9.0 (2026-10-06)

### Features

- **cli**: Enable HyperEVM vault inspection
  ([`eeaf5ff`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/eeaf5ffe0ed89dc1255501f02e9d56fd146ca9e0))

- **sdk**: Model HyperCore reads in simulations
  ([`a447497`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a44749752f3fe84161cffaaad7fba69d2cb02647))

### Refactoring

- **sdk**: Keep the HyperCore model in the tests behind a generic simulator hook
  ([`9f03b51`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/9f03b51f079111d1790d8cfe6198d401af399619))

### Testing

- **sdk**: Simulate a crosschain supply into the HyperCore vault and back
  ([`86f5d9b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/86f5d9b599bc5c26594b4e529c3e799dbdb998f1))


## v3.8.0 (2026-10-05)

### Bug Fixes

- **readiness**: Flag manual execution on deliveries into HyperEVM and keep TESTTR informational
  ([`7acd620`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/7acd620042ac1e6558cefbd1f51031737576e114))

- **sdk**: Compose folded simulation overrides
  ([`3638e7d`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/3638e7d70b8495e236a6eede39ca484abbfb60c7))

- **sdk**: Distinguish HyperCore transfers in transit
  ([`413e568`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/413e568e1416e9c13bf7f10de2851c37423bd282))

- **sdk**: Gate attestations on command receipts
  ([`05c22c2`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/05c22c2bb3780bbab74e9a2708cd397aefccd670))

- **sdk**: Gate attestations on in-flight CCIP recalls
  ([`e716bcb`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/e716bcbcdd23f6613849a990391f40fa2b5957d0))

- **sdk**: Gate CCIP OnRamp layout by version
  ([`995533d`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/995533dc640b9e08453e28dddd097f5114b24d8a))

- **sdk**: Harden crosschain simulation and readiness gates
  ([`36967f2`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/36967f22ae0fd45fd071a8df007925878e81e098))

- **sdk**: Keep an empty simulated block's overrides for the next sent block
  ([`353e256`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/353e256371ef4286b14543a78826c9d97cb8c81a))

- **sdk**: Merge same-block state overrides
  ([`65cddf4`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/65cddf47b899884a5a77fbb6513e05d7a8273cc2))

- **sdk**: Model simulated block timestamps explicitly
  ([`e0a04ce`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/e0a04cefd0ff51ebc419c1b2581248b32ca49d60))

- **sdk**: Read CCIP decimal conversion rate
  ([`c136a24`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/c136a24d49b0e6c2927648d8aa79f43daad2b08f))

- **sdk**: Refuse CCIP relay across differing token decimals
  ([`286dc93`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/286dc93953a155b71877f27fe93258be84fd3745))

- **sdk**: Reject duplicate chain config in crosschain transports
  ([`eb1cb3e`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/eb1cb3e5bcf49906e63aea75347fec84d2fd72f1))

- **sdk**: Reject noncanonical crosschain substrates
  ([`3407e29`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/3407e2902bbada74af5485a2e5ba0332e2833149))

- **sdk**: Reject unenforceable CCIP receive floors
  ([`3408f55`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/3408f5544b491403970c62ba0c18a359724356bd))

- **sdk**: Report no revert reason for a successful simulated call
  ([`291fd3f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/291fd3f6d414035d6f14f112e5882d1bd2530342))

- **sdk**: Require explicit Stargate asset and decimals config
  ([`a7bfc3f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a7bfc3f300b6109b59a35198524f6e5187fca990))

- **sdk**: Settle crosschain relay at round limit
  ([`a649068`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a649068d5a9fa121234ee515a86cb62d5f78e15a))

- **sdk**: Validate crosschain envelope types
  ([`1333575`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/13335756290f6fe55d7bb2bb5461275b161d0c7e))

### Build System

- Bump vulnerable transitive deps in uv.lock
  ([`72dadf8`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/72dadf8dbef7f5c81e35bb0e14de2fdeb635a5dd))

### Chores

- **sdk**: Move the HyperCore open items to the monitoring repository
  ([`2fa49a2`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/2fa49a227b97907ab12bf85ec9e191c28cd9ade3))

- **sdk**: Reword the fix references in the crosschain test comments
  ([`b5b9d84`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/b5b9d84dab023037f8db32fc81e7ffd049185af5))

### Continuous Integration

- Drop the crosschain readiness GitHub workflow; the probe runs locally or from the monitoring
  repository
  ([`a67a25e`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a67a25e3918dc4f9e4a6e0a48139e4aa67e30312))

- Isolate crosschain readiness checks and report USDC availability
  ([`cdefe19`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/cdefe1958ac379af46bc6d61cb45d704841fb44b))

- Run the crosschain readiness workflow on demand only
  ([`ddddedf`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ddddedf5b25e69704940c539ce50da3d9a4f5e52))

### Documentation

- Mark HyperEVM vault tooling gate as open
  ([`cea63dd`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/cea63dd18e5a1a22a0dee9c956cdea564e515a41))

- Track crosschain SDK follow-ups
  ([`ba3271d`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ba3271d74bfe16ac6f75c0dfbbf6113322347bda))

- **guide**: Document the flash-loan callback handler step and HandlerNotFound
  ([`72fd4be`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/72fd4bec7320dca2e52a9a779d9da467c0c68757))

- **readiness**: State what an unlisted manual executor does to the executor verdict
  ([`1a81958`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/1a819585ae7503e0d297b9a698d17b55cdf1a525))

- **sdk**: Add the crosschain CCIP lifecycle example (Arbitrum hub, HyperEVM spoke)
  ([`eedbc8b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/eedbc8b363ffb9e6f96f23f27338b8ae13d277f8))

- **sdk**: Drive the crosschain example on the v3 canary deployment
  ([`129fd8c`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/129fd8c91d281519c226bbed1c84c473f55436fa))

- **sdk**: Hand off crosschain follow-ups before draft PR
  ([`7049457`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/7049457623840a3c07660f042255c22fa4a74274))

### Features

- **cli**: Flag granted substrates whose middleware-priced token cannot be priced
  ([`8b24430`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/8b244301f9e2632c2127bc5a4e7881ae2785f4aa))

- **readiness**: Derive HyperEVM manual execution from the Chainlink executors' big-block status
  ([`3726be9`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/3726be92c82212c9b0c2b4692e1709fd4e99ea48))

- **readiness**: Flag deliveries above HyperEVM's small-block gas limit
  ([`f88eb12`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/f88eb12a3cfeecc7028ea14d4a5708c10d83533c))

- **readiness**: Flag the dispatcher deployment as manual on the HyperEVM lane
  ([`71a5b67`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/71a5b67fec084b84f75696564522c2eed5604efe))

- **readiness**: Gate the TESTTR asset and lane on the v2 pair
  ([`28c6b5f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/28c6b5ff5bd505e9b86ff5e9695f7cbde5ee4564))

- **readiness**: Probe the pilot-v2 factory pair and the canary creator
  ([`28d92c4`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/28d92c4c3a0d7204621e5c8dfd8bd9ab82583c2b))

- **readiness**: Probe the v3 factory pair and flag manual execution per message kind
  ([`8719100`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/87191002045caa712026a906b527cd747bec5be0))

- **sdk**: Add crosschain Plasma Vault support over Stargate and CCIP
  ([`a49902d`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a49902d57efa114c1d6daf00be35f43d9b3db02d))

- **sdk**: Cap a simulated call's gas explicitly
  ([`f47ba01`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/f47ba016accef90cb6e0f21ce9156e8bb881c7e8))

- **sdk**: Compose call result transformations
  ([`667ca5e`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/667ca5e7719d39686c3549d646ac55597ffe62aa))

- **sdk**: Crosschain discovery, lane attestation and named custom errors
  ([`d1b8c7f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/d1b8c7ff57918e48897d4d0d728a901927d0cc7b))

- **sdk**: Decode PathConfigOptionsInvalid and RouteToLocalChain reverts
  ([`6518061`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/6518061af23ad5d83e8783262ba781fac86f88d6))

- **sdk**: Decode the CCIP crosschain events of both contract generations
  ([`52605bf`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/52605bff968a0b60d041b08d6d122bdaf8efad19))

- **sdk**: Encode the CCIP factory's governance calls
  ([`4e7296d`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/4e7296d7e7abf4f0a2d303b2e3185b1cc012fbaf))

- **sdk**: Expose a simulated call's decoded revert reason
  ([`c695541`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/c6955412f808208b81155b2d562b946701260373))

- **sdk**: Expose HyperCore transfer outcomes for market 55
  ([`684dd68`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/684dd68383fc265b4fd7a1d1bdb2f14af2fbf59a))

- **sdk**: Fund simulations by ERC-20 storage override and track spoke readiness
  ([`c6cfc84`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/c6cfc843fe82bf07030f3dd3e37aedf880aab870))

- **sdk**: List a CCIP router's OffRamps per source chain
  ([`27e6943`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/27e6943f2fc855c9adb0ab350fb9135b9985af6a))

- **sdk**: Name the Botanix and Ink chains
  ([`4472205`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/44722058c22351ed30ed86376bf795e250e7038e))

- **sdk**: Quote a CCIP send's native fee by simulation
  ([`cd7210a`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/cd7210a9c0cbfe90da705f56bc3c2c7d0327ddb4))

- **sdk**: Read CCIP lane and token-pool readiness on Chainlink's contracts
  ([`a180329`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a18032915ff427772fd26ee7893c93796d982d96))

- **sdk**: Read the CCIP 2.0 OffRamp and execute a verified message manually
  ([`94e4c7a`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/94e4c7a8a621e25fb9c559650e233a9bd05f26b7))

- **sdk**: Simulate crosschain contract deployments
  ([`3ae8abb`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/3ae8abbe2e7cac8ba2b29a5cf60bb9b6059ee37e))

- **sdk**: Wrap the v3 CCIP factory's dispatcher deployment gas limit and keep one event registry
  ([`4935a62`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/4935a629b840658ed43ec2d2eb5abcc34b5f3911))

### Performance Improvements

- **sdk**: Batch ERC-20 balance slot probes
  ([`bb8c1ce`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/bb8c1cebb32853e6d0d4478f0ab154a5276b9727))

### Refactoring

- **readiness**: Read the dispatcher deployment gas limit through the factory wrapper
  ([`46e5c61`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/46e5c61f087455f96ddc9ca9568ebd642d7db46f))

- **sdk**: Polish crosschain SDK surface
  ([`44b7cc5`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/44b7cc581d82094c7cf04f252f2c364b33d06fc2))

### Testing

- **sdk**: Attest the redeemed amount before the recall and read the executor's update interval
  ([`c5bbc50`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/c5bbc502836651341d37b6d59dd24c8a2fe42077))

- **sdk**: Compile the crosschain contracts from the fixed v3 source
  ([`0515209`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/0515209fe8b452b6d960dc759b5b061c46a19857))

- **sdk**: Cover CCIP recovery and USDC deployment rehearsals
  ([`51b8eb4`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/51b8eb4191d727b8884e6273ef7dcf6794ceb6c9))

- **sdk**: Cover full Arbitrum-HyperEVM CCIP lifecycle in simulation
  ([`f5f2ec1`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/f5f2ec1d7ab2a3666694ffa90f39f5a06b2eb027))

- **sdk**: Drive the crosschain lifecycle on a moving clock
  ([`9e51316`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/9e51316d9815a4f3249ce92b068120c3febc0c25))

- **sdk**: Fail closed on unlinked placeholders and read the rehearsal's own delay and route limits
  ([`c511f52`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/c511f52f48680173495edbb393f82b5bde7bef4c))

- **sdk**: Link Foundry library placeholders in compiled artifacts
  ([`a2fc487`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a2fc4877213e1084fa222a53aaeb94eafe823bed))

- **sdk**: Pin HyperCore market-55 deployment identity
  ([`eb47ce2`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/eb47ce292f7790e4eb7b5a4debe88522c08c34c6))

- **sdk**: Pin the factory runtime code and run the v3 deployment-gas timelock live
  ([`2f51583`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/2f515833851bcc2471caffca1b0eceaf585832d2))

- **sdk**: Pin the fuse source, re-pin USDC acceptance and check token delivery gas
  ([`53eb5ef`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/53eb5ef334dc1072a09e5ce9cb10442a17bcd0bb))

- **sdk**: Pin the live Arbitrum → HyperEVM USDC canary as a lifecycle fixture
  ([`71d8ac9`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/71d8ac90f4203dea62cd2afc476b8f9facd05b1d))

- **sdk**: Pin the reconstructed CCIP pilot build identity
  ([`f7fe270`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/f7fe270ccd0d757196edcee1946da8e6901c63d4))

- **sdk**: Pre-wire HyperEVM as the next crosschain spoke
  ([`0960705`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/0960705d1b1c9eb03f3106b118c67de1cd3aeee4))

- **sdk**: Rehearse a source-generation factory pair on both CCIP accounting generations
  ([`e7ec5aa`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/e7ec5aaef1c1c01a5204ab13dd860673bbb55975))

- **sdk**: Rehearse the v3 factory pair and its canary, retire the pilot generation
  ([`5f353cb`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/5f353cbe5abb4c24b9226a6199f8757c6d8195ab))

- **sdk**: Run the lifecycle on the live pilot-v2 factory pair as a third generation
  ([`9376e12`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/9376e125b00c56c3e2048700d6ec4d7346232f89))


## v3.7.0 (2026-10-02)

### Build System

- Declare hexbytes as a direct dependency
  ([`3ebec4a`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/3ebec4a1cbd4a0f8986803b3abeef91f1bb74587))

- Require Python 3.11+ as 3.10 reaches end of life
  ([`ab9fea4`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ab9fea4eee761440392ac58fec9bed55175204be))

### Documentation

- **examples**: Correct the role admin chain
  ([`b03d2df`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/b03d2dfe3c42b83050bb7ab5018a8f6d228db091))

- **examples**: Label the Aave example's time advance
  ([`82de866`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/82de866aaa7b5a274b99f9569df64b1e28fb061c))

- **examples**: Require examples to agree, or to say why not
  ([`b4aef80`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/b4aef8092316bf5bfc5c022209dd9c5bb3aaf547))

- **examples**: Require simulation-only constructs to be labelled
  ([`8d145fe`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/8d145fe9884fdd1c121bbe1dd7551904fc41e78a))

- **sdk**: Add external-state margin-leg example on Base
  ([`b6b92da`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/b6b92daad7aa6fa56045d3efd7006070bc04e011))

- **sdk**: Correct the executor's stale and overstated docstrings
  ([`237aaf8`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/237aaf858532c696d984026fed009dc5149de98c))

- **sdk**: Describe encoder() as the ctx-less hatch it is
  ([`a6a81c2`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a6a81c2c11da497ec8e12d1bab243c1ad1994c4f))

- **sdk**: Finish the de-duplication and cut two dead clauses
  ([`c565fdf`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/c565fdfdeced6d544b2092b3f87e19d73a9f4002))

- **sdk**: State each executor rule once
  ([`d7d1601`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/d7d16015c6c4819bc21be5ebe32bcc8748868323))

### Features

- **sdk**: Bind find_balance_proposed to a chain and verify its hash
  ([`e01b3e5`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/e01b3e50f1862c3f8243ab10c4a4044586e6c3c9))

- **sdk**: Build the external-state createExecutor action
  ([`bc8c09d`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/bc8c09dbd0cfc40b21b3fbc4e1e4e99fd52a94d0))

- **sdk**: Expose ExternalStateExecutor.balances for market 50
  ([`349e3ae`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/349e3ae6f939d32b066992d3c2ce1d941aa7ffcc))

- **sdk**: Expose ExternalStateExecutor.last_updated per account
  ([`5ba9107`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/5ba9107f8462f2b169e836e6efe75764518a25a1))

- **sdk**: Sync the external-state executor's substrate cache
  ([`4de1ea7`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/4de1ea7661504ad3be415e9b6c3c61d9f57abcce))

- **sdk**: Verify BalanceProposal readers and harden mark_nav
  ([`56c3496`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/56c3496936fb97b28ee77cbeefb48df8a4a0b1fd))

### Refactoring

- **sdk**: Derive the BalanceProposed topic from its type list
  ([`61e9c74`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/61e9c74eddc2722c75772abf001daf9273730828))

- **sdk**: Pin the executor's event and struct layouts upstream
  ([`5621e52`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/5621e5282cc399c231762732c3b0082e286f3337))

### Testing

- **sdk**: Pin and simulate executor creation and substrate sync
  ([`482f504`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/482f504574b353631f4541cdbad314f092a93b2f))

- **sdk**: Share the eth_simulateV1 response envelope
  ([`a793ab8`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a793ab84acef3d2ef702c6c945f7cefb7d04f239))

- **sdk**: Share the executor's repeated fixture constants
  ([`060ed17`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/060ed173d130926351a4938547ed3925f472ccfa))

### Additional Release Information

- Python 3.10 is no longer supported; installs on 3.10 resolve to the last release that supports it.
  Upgrade to Python 3.11 or newer.


## v3.6.11 (2026-09-29)

### Documentation

- **sdk**: Add Arbitrum Euler V2 looping example
  ([`a2a2834`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a2a2834d013d8f21be91e7bc6d885cbab62f42b4))

### Features

- **sdk**: Add callback handler configuration
  ([`e6a7bb5`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/e6a7bb56da38744b68f7db8a4c38ff22fa8f5beb))


## v3.6.10 (2026-09-24)

### Bug Fixes

- **cli,mcp**: Mask provider URLs in config show output
  ([`d792bde`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/d792bde28fc6e73c303859819facd6b9a6bd30fa))

### Documentation

- **sdk**: State the real Call preview rule in the architecture guide
  ([`c32c2b0`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/c32c2b0b8bd2f96a92d37074e658051b9cc20b0d))

### Features

- **sdk**: Add Multicall3 to batch view Calls into one eth_call
  ([`585882c`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/585882cb72df83a6692ad6aafc30b8a2bd0aeb77))

### Performance Improvements

- **sdk**: Batch vault_info reads through Multicall3 in concurrent pipelines
  ([`3dcf2e9`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/3dcf2e931dddcf1a76befc2a6e07bf849326d57d))

- **sdk**: Stop refetching eth_chainId around every eth_call
  ([`4f32a41`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/4f32a419d53caa2294f451c129aa2aa59beb54c2))

### Testing

- **sdk**: Import the multicall test helper like the other test helpers
  ([`6410ff9`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/6410ff98c9e1e42ed5c647ab4c8d044f371c2ffa))

### Additional Release Information

- **cli,mcp**: `fusion config show` and the `config_show` MCP tool no longer return the full
  provider URL. Read `~/.config/ipor-fusion/config.json` for the stored value.


## v3.6.9 (2026-09-14)

### Bug Fixes

- **sdk**: Decode clone addresses from receipt events
  ([`db7410d`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/db7410d136d4620ad14812319f588dc96a8df9bb))

### Additional Release Information

- **sdk**: After broadcasting clone(), derive deployed addresses with
  FusionFactory.decode_clone_receipt() instead of using an earlier .call() preview.


## v3.6.8 (2026-09-11)

### Bug Fixes

- **sdk**: Read each Aave V3 market from its own pool, SparkLend included
  ([`dd4e754`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/dd4e754b85d41bed5466d3bf5a8daef5284e21e5))

- **sdk**: Reject every spelling of the zero address
  ([`669ecc1`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/669ecc154807d600bfa6ea3d3ecf60e5051f0adb))

- **sdk**: Reject zero address in universal-token-swapper substrates
  ([`8350678`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/835067899d6842519bbc67084d41a058b1977a2c))

- **sdk**: Treat Aave V3 reserves not listed on the pool as empty positions
  ([`ef27045`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ef2704565e6284f0a18419aaba4ba7c061e95493))

### Chores

- Ship the ignore rule for .claude/settings.local.json
  ([`853afa9`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/853afa99d10cb2065e15797cfc3e48303f61e34e))

### Features

- **sdk**: Add the SPOL_UNSTAKE market id (424243)
  ([`9b5bb0d`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/9b5bb0da613bf8d372403a37920033be4a3d6f13))

- **sdk**: Encode and decode external-state substrates (market 50)
  ([`a1f4010`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a1f40109c38a0ab5a7074be892926b9bc82d7a1f))

### Refactoring

- **sdk**: Share substrate encoding helpers across markets
  ([`0e81c75`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/0e81c75178669f67a881b90169267f9883962fa5))

- **sdk**: Validate inside the shared address-substrate packer
  ([`1790dd2`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/1790dd22717d95a91f83279de59cf5e4c43d1e68))

### Testing

- **sdk**: Drift-check the Solidity mirror enums at a pinned upstream ref
  ([`68d64e4`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/68d64e41dca6fdef66e375517485b0880a7537e9))

### Additional Release Information

- **sdk**: Fetch_vault_lending_health() reports Aave V3 Prime and SparkLend health only when given
  aave_pools (market_id -> Pool, from AaveV3FuseReader(ctx, balance_fuse).pool()); without it, only
  AAVE_V3 is reported, from the chain's Core pool.


## v3.6.7 (2026-09-08)

### Bug Fixes

- **guide**: Strategies compose registered fuses
  ([`4d1b098`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/4d1b09871a850411c559414285fe715109f1e1c8))

### Documentation

- Point agents at the ipor.io llms.txt index
  ([`a5e6a8f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a5e6a8f95c25ef7c8f1351bdbb3e3e427aae06d3))

- **sdk**: Add advanced Euler V2 credit-market vault example
  ([`8b1938b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/8b1938b011e679b27361401dd89299e1f6262e09))

- **sdk**: Add simple Aave V3 vault-from-scratch example
  ([`0a3ac07`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/0a3ac07f27688007a51536130e8f5e2b9d01ab9e))


## v3.6.6 (2026-09-07)

### Bug Fixes

- **sdk**: Repoint the PyPI documentation URL and add agent entry points
  ([`9b032e9`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/9b032e94169333ffa862d728111d59e53f733573))

- **sdk**: Run the guide's addresses in the test, drop the invalid prompt argument
  ([`41249cf`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/41249cf354c6f66e72cf3359cb532960e4ec3ee9))

### Chores

- Describe the plugin marketplace
  ([`5f60f4b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/5f60f4bef29547cc7c18a1c36b042b6725e5cd2d))

### Documentation

- Add AGENTS.md as the single agent instructions file
  ([`ab78b94`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ab78b94e227272c7cfa182ab85701dccede42b1c))

- Correct AGENTS.md against the current tree
  ([`a58274b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a58274b5e97f6a06f08fdb230fc05d6dedcb47b3))

- Document the SDK usage model for consumers
  ([`681cf2b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/681cf2b04ad73a1bbca602823584f9bdac5d5f77))

### Features

- **sdk**: Serve the deploy walk as fusion://quickstart and a deploy_vault prompt
  ([`9038e81`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/9038e8103adc61b07669c22612b2e7eedf073a94))

- **sdk**: Ship an agent guide as fusion-mcp resources and prompts, and the first skill
  ([`aaac49d`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/aaac49d4e2556a76b20a1a0f22318148125456dc))


## v3.6.5 (2026-09-03)

### Bug Fixes

- **sdk**: Resolve Morpho Blue per chain and reject unknown market IDs
  ([`eb1e01f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/eb1e01feec616b1051028c87db910754c1066479))


## v3.6.4 (2026-09-03)

### Bug Fixes

- **sdk**: Substrate decoders for swapper v2, flash-loan tokens and Uniswap V4
  ([`0c98151`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/0c98151e20faa05a9967ff6b25396a66969e364a))


## v3.6.3 (2026-09-02)

### Bug Fixes

- **sdk**: Treat zero-address WithdrawManagerChanged as no withdraw manager
  ([`5d97493`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/5d974932872578ce5c57bbb16a97b83dd5896b6d))

### Testing

- **sdk**: Describe the zero-address withdraw manager regression in SDK terms
  ([`25bdb59`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/25bdb59bb4df90665978beb12680e78554c821c0))


## v3.6.2 (2026-09-01)

### Bug Fixes

- **core**: Use EIP-1559 base-fee headroom for maxFeePerGas
  ([`ebbfe49`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ebbfe4981ae471f3231a4a9609210d76e67a39bd))

- **sdk**: Decode AAVE_V4 substrates per the deployed AaveV4SubstrateLib
  ([`9438f6b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/9438f6bd69447a1c9af8b1af492cfce17a4bfcd2))

- **sdk**: Reject invalid changelog_since versions
  ([`6fb5ec2`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/6fb5ec2ef234b2fdc83e53416f3fd8fe0ca7964c))

### Continuous Integration

- Bump pypi publish action to v1.14.2, lift the hatchling cap
  ([`b3c6047`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/b3c60473e7a36f5e560a1a3e253cb96fd9bc02ff))

### Features

- **core**: Add external-state NAV propose/confirm + mark_nav
  ([`f124430`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/f1244309659d1040066d77ea14e1f54cdd0ceb4b))

- **core**: Add gas-estimate / build-transaction on Web3Context
  ([`22d4c11`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/22d4c11facfcd10e0157744c769fa12aab21de9d))

- **core**: Resolve external-state executor + NAV proposal hash
  ([`4504030`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/450403093dc8be9994d9e73eef07cf3522aeecb1))

- **sdk**: Add AsyncActionFuse (market 40 enter/exit)
  ([`613ee09`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/613ee0955011538f69bee6cf3769446edcd2223b))

- **sdk**: Add AsyncActionSubstrates encoders (market 40)
  ([`9db48cc`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/9db48ccf7084adcbb841e0b57bfde11cf48a2b64))

- **sdk**: Add EXTERNAL_STATE name for market 50 (RWA alias)
  ([`72a3229`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/72a32294d647a0079610cb0a2d2d8495f725bd1d))

- **sdk**: Add ExternalStateOperationFuse (market 50 enter/exit)
  ([`62dfa39`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/62dfa39f5058ad9027b6284ba247264129cbdc0f))

- **sdk**: Add PriceOracleMiddlewareManager write methods
  ([`c6d4692`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/c6d4692964bf0e4931cf6161c5ff72c5750b3c93))

- **sdk**: Add typed substrate encoders for universal token swapper
  ([`00849b7`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/00849b76de07bfdf2966ad69af41883c9c966623))

- **sdk**: Add updateDependencyBalanceGraphs setter to PlasmaVault
  ([`7a2684e`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/7a2684ee76a9981830e51b7e80a8882c7e47c096))

- **sdk**: Support minAmountOut ABI revision in UniversalTokenSwapperFuse
  ([`fc6fc52`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/fc6fc5262707d35842b47cb91dd999ee19b5b3bb))

### Refactoring

- **sdk**: Share substrate-encoding helpers across fuses
  ([`42fd17f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/42fd17fddd6abd5dc8049b7e0c19064e901ddaca))

- **sdk**: Unify non-negative validation across fuses
  ([`5ed454d`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/5ed454d2d42cca2e1eca1f7d4335482c13050fc0))


## v3.6.1 (2026-08-20)

### Features

- **sdk**: Name the address-pack substrate decoders
  ([`9b95106`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/9b95106d19bfdc7387679c5c45175389d6ca0ffd))


## v3.6.0 (2026-08-20)

### Bug Fixes

- **mcp**: Report package version in MCP handshake
  ([`d54e490`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/d54e490082e31b67cc48aa9e76d948dc8e0bd333))

- **sdk**: Export MerklClaimWrapperFuse at top level
  ([`0a09488`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/0a0948868043120da1b18c49dfe9f6b343627b4f))

### Build System

- Switch semantic-release to the conventional parser
  ([`833f9ea`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/833f9eac675db9bc70a35b29987e838d680f1a62))

### Continuous Integration

- Restore changelog generation, assert it on release
  ([`32d115d`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/32d115d8862c007d81a3ac50a3bbb23f0b542cb7))

### Documentation

- Regenerate changelog from git history
  ([`01a3a45`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/01a3a4545a5441318a67f470c0578d472cf47250))

### Features

- **cli**: Add a changelog command
  ([`26e118a`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/26e118aa125282da4f83358c495df5bd1004b0f7))

- **mcp**: Add a server_info tool reporting version and changelog
  ([`643e0dd`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/643e0dd0b2273ca5208daa80e170ec776e92621d))

- **sdk**: Expose package version and changelog via about.py
  ([`b7f950b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/b7f950be0f1cd7e6ebb9c2372218708f590ca493))

- **sdk**: Expose repository URL from package metadata
  ([`c348611`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/c348611b1f9bdd85e646093776db0a37946af1ed))

- **sdk**: Public substrate decode API with AsyncAction decoder
  ([`3add238`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/3add238db1ad51e0679a6f403a5a914a33ee5452))


## v3.5.0 (2026-07-30)

### Bug Fixes

- **sdk**: Surface eth_simulateV1 error objects as revert reasons
  ([`4d44f5a`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/4d44f5a1e0434efce88c184a8564974c18968b7f))

### Features

- **sdk**: Add chain registry with vault-tooling support gate
  ([`e6a881a`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/e6a881a9c5d923d17f47d3d9b21ac8120415d276))

- **sdk**: Add MerklClaimWrapperFuse with simulateV1 usage tests
  ([`0785e2a`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/0785e2aedbf5ba17ba2b1f5a030ee210879521ce))

### Testing

- **sdk**: Re-pin Merkl wrapper simulation to production state
  ([`e34c2ed`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/e34c2ed1261a3c360c612e2b008c344955277a33))


## v3.4.0 (2026-07-29)

### Bug Fixes

- **sdk**: Require type-defining reads in Morpho/ERC4626 gates
  ([`9212fa4`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/9212fa424188d18f295f7ea9ae54ba85056b63a8))

### Chores

- Remove ticket IDs from committed content
  ([`55155da`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/55155da96dce8afa682131076c6f151c2cd4ed3c))

### Documentation

- **sdk**: List the fee wrappers and the fees block in the README
  ([`aac9f54`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/aac9f54b658caacda13f409dbc9d76dc18ff7947))

### Features

- **cli**: Add a Fees section to vault info
  ([`481f47a`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/481f47a8b4b8316c1f90798546a505e07fff21d2))

- **mcp**: Type the fees and withdraw-manager blocks
  ([`0a21a64`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/0a21a644208419afad0855a855db0ac2c12e57f8))

### Refactoring

- **sdk**: Promote WAD_DECIMALS to a public constant
  ([`87c5e5b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/87c5e5bff5a0db7fc1bee91780794144073d45f0))

- **sdk**: Rename foreign_getter flag to has_foreign_getter
  ([`c014b24`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/c014b2492ac0d3a81ad29ac68dee23bc3560c54d))

- **sdk**: Type the oracle-mapping underlying-asset block
  ([`9c154c0`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/9c154c0f9ea4d92a3ec5d5ccb97e88741862670d))

### Testing

- **mcp**: Enforce models.py import-graph rule
  ([`fac11fb`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/fac11fbd24113a1c544cd66fbbe2737b17a2ffbc))

- **mcp**: Whitelist models.py runtime imports explicitly
  ([`43721ae`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/43721ae907fccb3efaca6a0c4bcce8dc173342c7))


## v3.3.1 (2026-07-23)

### Bug Fixes

- **sdk**: Classify DualCrossReferencePriceFeed before Chainlink in oracle mapping
  ([`323bab0`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/323bab06b52d6069e9da05da0cdee5845dee5711))

- **sdk**: Propagate unresolved dependency status in oracle mapping
  ([`995c0ac`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/995c0ace2008957bc6f0e085d15e5b9d03db50d3))

- **sdk**: Report middleware-fallback pricing as resolved in oracle mapping
  ([`23d7827`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/23d7827ae722e718317869b16b2e3084ac91c0f6))

### Build System

- **deps**: Pin pyright exactly at 1.1.411
  ([`18f1544`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/18f154445eebf62f0cfaafb4cb077ae25ab8ad4a))

### Chores

- **sdk**: Inline event-collapse semantics in oracle-mapping docstring
  ([`d959f3e`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/d959f3e6c926350b84d3738227d61fefb67e331a))

### Features

- **sdk**: Add feed description and full round metadata to oracle mapping
  ([`c6c0b4b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/c6c0b4bddfe9aab14645206c7721a07e961f24d7))

- **sdk**: Add UTC twins for oracle-mapping round timestamps
  ([`11e27e9`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/11e27e9c64eafc71f74c08cc1a2a78029fe92aa8))

- **sdk**: Grade Chainlink leaf evidence into confirmed and chainlink_style tiers
  ([`72f2fce`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/72f2fce8063814fe2083f27997d827e088c00532))

### Refactoring

- **sdk**: Make oracle-mapping price null when unreadable
  ([`6c497e3`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/6c497e30d2163e783fe946324f8cff977ce439ac))

- **sdk**: Rename answer_decimals to decimals in oracle mapping source_detail
  ([`c405a21`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/c405a21fe87f99a64d5208e2a0082419c6b7672d))


## v3.3.0 (2026-07-17)

### Build System

- Refresh uv.lock in the semantic-release version commit
  ([`3dfd0f4`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/3dfd0f469ac18209143ff95807b4352031b58b13))

### Chores

- Refresh uv.lock after 3.2.0 release version bump
  ([`78fcc1b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/78fcc1b1da3e9630f1809b3f5caa1818d0728e1a))

### Features

- **cli**: Add vault oracle-mapping command
  ([`516086e`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/516086e6eb990f204959bbb3e7f61558419772f0))

- **mcp**: Add vault_oracle_mapping tool
  ([`5af2e89`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/5af2e890142ec4fbf671f3976cafff9fd9d0993d))

- **sdk**: Add oracle-mapping reader (port from ipor-fusion-dev)
  ([`37c86bd`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/37c86bdc306db4c002528febbb59cd8dbb7b63d3))


## v3.2.0 (2026-07-16)

### Bug Fixes

- **cli**: Friendly errors for role scans, validate --role before RPC
  ([`11d9e6e`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/11d9e6e4258053fb0e67d192e7d86931f0e3fee6))

- **cli**: Probe vault info target via resolve_access_manager
  ([`380e7e3`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/380e7e3fa59d96409061218ef5dca2fb3581aa23))

- **core**: Dedup role accounts by (role_id, account)
  ([`5e2cd2f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/5e2cd2f104205394f9a5e96cbc9ce557b50e3519))

- **core**: Make resolve_access_manager guards typed and block-consistent
  ([`dfd6a72`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/dfd6a721efd809ada12cfb5bb1edfc0c3c71054c))

- **deps**: Declare eth-utils (imported directly)
  ([`8cadcb8`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/8cadcb871c6ad544126680ff8fb4cba74ea1ccf0))

- **mcp**: Add criticals to HealthCheck model
  ([`efcede8`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/efcede8ed72f9f742584a0ae106cdbcc6d73e4f7))

- **mcp**: Adopt typed guard errors in vault_info
  ([`f46fde1`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/f46fde1c68196ea114aa073fbac07aff0040b35f))

- **mcp**: Move vault_role_accounts arg docs into inputSchema
  ([`0e48a35`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/0e48a3516f6f4a1162aa344e6fe8977aa74236ba))

- **mcp**: Sync VaultInfoResponse with vault-info dict builder
  ([`049ca75`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/049ca7515176a0e48bdc26434289970d5212b759))

- **mcp**: Use resolve_access_manager probe in vault_info guards
  ([`e5a229a`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/e5a229aa83ea17eebcf275a125edab2ab71b2cb0))

- **sdk**: Resync market ids with IporFusionMarkets.sol
  ([`58cb410`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/58cb4102b2349cc4b4ee8b32d4852124e9369e4c))

### Build System

- Add build.sh and enforce locked uv.lock in CI
  ([`7f3dfb4`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/7f3dfb41294152ce2d06c0830e88e891cb44418c))

- Add uv (PEP 621 metadata + hatchling backend)
  ([`7678be9`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/7678be9cd4f0cfeac945743e4bfcba69991f28b3))

- Drop host .venv before in-container semantic-release build
  ([`d2595a6`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/d2595a624b75ed88e3a6dc09b4b349ed8e0b30f5))

- Install uv inside semantic-release container for build_command
  ([`aae879f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/aae879f9f64ad57d02482e1f1148a900b32f7b65))

- Pin pyright venv for editor resolution
  ([`9b9dc6a`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/9b9dc6a3bd435a8aa8d35e2b9be7456aeb3d3a30))

- Remove Poetry
  ([`5ecc14a`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/5ecc14a399d2ed4d52fed0b17923784b6bd719aa))

- Replace black + pylint with ruff (config only)
  ([`54bd7af`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/54bd7afd2d96cc06d6779dd3464f8d846a14d3e4))

- Replace mypy with pyright (sync with dev)
  ([`af19eb3`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/af19eb3cca3f4ac99153452e373b2c4207a61991))

- **deps**: Bump eth-typing to >=6
  ([`fd239f3`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/fd239f30a60959b540d4c9ce22506018d3c64a98))

- **deps**: Bump pytest to >=9.0.3 (fix CVE-2025-71176)
  ([`9b78d29`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/9b78d293967427f95c7320e8e9879b06b0df1065))

- **deps**: Bump pytest-cov to >=7
  ([`30a82b0`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/30a82b0a2734291fdc0a23294a9382e26683261d))

### Chores

- Bump mcp to 1.28.1 (GHSA-vj7q-gjh5-988w)
  ([`2137855`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/2137855a8b71aafc59f996b26c7e550d9acc70e7))

- Ignore the ruff reformat commit in git blame
  ([`d4d4d3f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/d4d4d3f425208734f0be0a6a296aec90edc0504b))

- Remove dead pylint disable comments
  ([`4f1615b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/4f1615bf72a07f49e6a9924c2bdc099e1fa0a117))

### Code Style

- Apply ruff format + ruff check --fix
  ([`e484052`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/e4840522b0789c044c935adb43e5d542d7ecd607))

- Hoist test_mcp_server imports to top, drop noqa: E402
  ([`f416438`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/f416438180e22a66f45c0c9d0f032acb0f9834fd))

- Re-sort imports after rebase
  ([`70a484f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/70a484f10b629039cd3ccb94c63174c7c6429335))

- Resolve ruff findings (noqa + zip strict=False)
  ([`0ac69ad`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/0ac69add89248fa04ec8d56c4dfa3aa6fa38ef86))

- Ruff-sort imports in euler v2 tests after rebase
  ([`8ec9fcf`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/8ec9fcf2648cacc5675fe78990264651f5ea40e3))

### Documentation

- Drop stale Docker/Anvil test requirement
  ([`46af574`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/46af5743fc9c140f8724f53f4b84651bc8661101))

- Drop stale temp-notes-file mention in comment
  ([`ff44630`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ff44630f9fc46192cdfdefef69113e6a383a5a88))

### Features

- Expose per-request RPC timeout on Web3Context.from_url
  ([`702e3c4`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/702e3c420ad2563e3e2b8e3728ceb01be0b92b2a))

- **cli**: Add vault role-accounts command
  ([`a332ee8`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a332ee85ed44a63336a8b197dff307f8daaec4cc))

- **cli**: Include role accounts in vault info
  ([`657acc7`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/657acc7fdc8042554e3e20648f48db781ee8f3ff))

- **core**: Add RoleAccount.role_name, Roles.resolve, Roles.names_str
  ([`1df0cc7`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/1df0cc7e5b581efc6517581e10d3f0924950079a))

- **core**: Add typed vault guards and resolve_access_manager
  ([`e752a00`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/e752a00e0afcd25ce24ee5b2c813a5cdaa97d1af))

- **mcp**: Add role-account models and vault_role_accounts tool
  ([`32699de`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/32699de994dab774194a5ea9809b213ea915e396))

### Performance Improvements

- **cli**: Overlap role-accounts fetch with other vault info work
  ([`46a19cc`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/46a19ccbc462e3889217777edce5bad6e4971815))

### Refactoring

- **cli**: Extract shared command preamble into _build_ctx
  ([`81d7564`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/81d7564a26418318511489e961e9e46bf6307966))

- **core**: Single source for role-account row shape and sort
  ([`4f14819`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/4f1481990d024cceb461e0df88483145fd66e376))

- **sdk**: Rename NotAPlasmaVaultError to NotPlasmaVaultError
  ([`e701dea`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/e701dea29c624f2ca9e64d56a3b9345c42b8d555))

### Testing

- **mcp**: Restore TestSimpleResponseContracts class membership
  ([`4bc6d67`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/4bc6d67f1c43938430e0e849311e01361f5558c7))


## v3.1.0 (2026-06-25)

### Features

- **fuses**: Add EulerV2 fuse suite with Base fork tests
  ([`098e948`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/098e948c295b4dc91a09aa07dc2e57847e7d2f4f))

- **fuses**: Add EulerV2 swap + batch fuses with Base fork tests
  ([`ab1e7b3`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ab1e7b37891c8d57faef8bdce55e9f380308567c))


## v3.0.3 (2026-06-22)

### Bug Fixes

- Scope missing-ERC20-dependency check to multi-asset vaults
  ([`62ba3be`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/62ba3be12a3cec37378579aa1a0fc6d62ebd0d6a))

- **cli**: Annotate withdraw_manager_details fees as mutually exclusive
  ([`d849eb3`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/d849eb30b4b8a03c24667ba0e59d4ca1801fdd69))

- **cli**: Make vault_info block a plain int, split out is_latest flag
  ([`64fcb70`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/64fcb70b4f214405edb8a4a7bdb152d39b826b10))

- **cli**: Split balance fuses into venues and zero-balance capabilities
  ([`1c3e7bf`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/1c3e7bff46791a6b017078d85652d57e8bed9dc3))


## v3.0.2 (2026-06-19)

### Bug Fixes

- Python-semantic-release/publish-action hash
  ([`978d4ec`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/978d4ecefe4a81f6ecdac15b85c634884a6cf040))

- **cli**: Count idle underlying in vault info reconciliation (IL-7463)
  ([`da9acda`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/da9acdabb637d77dfb66a57d840e3937a9eea427))

### Features

- Remove develop trigger from CD workflow
  ([`9ed2cc4`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/9ed2cc40ade140d999e4f272bb2a3e4b46430b7b))

- Update GitHub Actions steps
  ([`f59891e`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/f59891e468ae16c48909d2b05bf4186f67379a74))

### Refactoring

- **cli**: Drop redundant underlying-balance assignment in erc20 loop
  ([`4a4fd03`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/4a4fd0326e135c6d3f82d7d14577947ba747ba6d))

### Testing

- **e2e**: Simulate a PlasmaVault from scratch on BASE
  ([`62490f1`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/62490f134d60a00af389fe2242406f6910ba54a2))


## v3.0.1 (2026-05-26)


## v3.0.0 (2026-05-26)

### Bug Fixes

- **core**: Checksum addresses in FusionInstance decoder
  ([`175b20f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/175b20f3d1a22d58e3bb9d582ac835144743a431))

### Code Style

- Apply black formatting to FusionFactory + clone tests
  ([`175b20f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/175b20f3d1a22d58e3bb9d582ac835144743a431))

- **tests**: Hoist imports + appease pylint no-member on ChecksumAddress
  ([`175b20f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/175b20f3d1a22d58e3bb9d582ac835144743a431))

### Features

- **sdk**: VaultSimulator (eth_simulateV1) + lazy Call[T] wrapper API
  ([`42606b6`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/42606b68df53fdaea349a9db312174b3f672594a))

### Refactoring

- **core**: Expose Call.calldata, drop encode_*_calldata statics
  ([`175b20f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/175b20f3d1a22d58e3bb9d582ac835144743a431))


## v2.2.0 (2026-05-08)

### Bug Fixes

- **cli**: Decode EULER_V2 substrates as address<<96 + flags
  ([`b246920`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/b2469202ddacaf604916313b50a1fda272b4a963))

### Features

- **cli**: Surface deployment lookup errors with structured codes
  ([`9976fb2`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/9976fb2a094380706c1f40eb6c1fd6766df8cade))

- **cli,mcp**: Migrate config_store and MCP tool I/O to Pydantic v2
  ([`578dc1b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/578dc1bfec6663698985d059976197723efbc947))

- **cli,mcp**: Orphan-fuse detection + morpho-blue market explorer
  ([`582dc71`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/582dc7193c278f19a4f29b3333a0a3c4f5d80739))


## v2.1.1 (2026-04-16)

### Bug Fixes

- **cli**: Deduplicate balance fuse totals and add pending withdrawal tracking
  ([`8a25f35`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/8a25f3524ccbfb959ce74ebc747f78fd4c6f8794))

- **sdk**: Chronological event replay in get_balance_fuses
  ([`6254d38`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/6254d385d3cf5ff254879b6fd4fe735d258794a9))

- **sdk**: Net balance fuses by Added/Removed events and deduplicate per market
  ([`e865154`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/e8651546b72efdaf8d30c5421c27151d8b124151))

### Chores

- Fix lint, typing and tests after balance-fuse netting
  ([`7d64b3b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/7d64b3bad3907cc39cb547c3cfbc8fb32004d1b3))

### Code Style

- Apply black formatting
  ([`576982c`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/576982c5fee0f76ae0f88b9fa67ab80ba6a12470))

### Documentation

- Use pipx for CLI/MCP install, make MCP section agent-agnostic
  ([`336b3ab`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/336b3abf96de9c5e1460edcbc8997696b221c669))

### Features

- **cli,mcp**: Per-market position breakdown for Morpho and Aave V3
  ([`8c951fb`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/8c951fb0f4f9b633c436d6ecb12afe8188338d37))


## v2.1.0 (2026-04-14)

### Bug Fixes

- **ci**: Bump pypi-publish to v1.14.0 for Metadata-Version 2.4 support
  ([`8f9dd56`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/8f9dd5698cd0b55b9acfdd0db4d845415e0e79e2))

- **ci**: Disable attestations for pypi-publish v1.14.0
  ([`7f74c54`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/7f74c544dd36b027e94119f8f1d2ecdc8310f74f))

- **ci**: Resolve pylint exit code 8 causing CI failure
  ([`8813f74`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/8813f746dcea85619778fb57127a6e7c76208a22))

- **ci**: Use commit SHA instead of tag object SHA for pypi-publish
  ([`ecad29e`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ecad29e20d92db15fbe1ebc095c9f8822c524bdf))

- **cli**: Reconciliation double-counting non-underlying ERC20 tokens
  ([`d461a6b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/d461a6ba9b9ad1ce6e73ccd364052ecb1a345a7c))

### Features

- Add CLI and MCP server for Plasma Vault inspection
  ([`093bb4d`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/093bb4d14be0eec12bfb80c9047b998892e067cd))

- Links & deployment block number
  ([`7e9d2fb`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/7e9d2fbf91f944b778fd6539becd47bfbb731ec2))

- **cli**: Add dependency balance graph to vault info
  ([`236e006`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/236e006c31ce79bb6ff976c041b9f6472aab9f82))

- **cli**: Add lending health monitoring and clean up CLI surface
  ([`14c9dfe`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/14c9dfe8b5197e5d81d01cf549920eb10c474b00))

- **cli**: Add share price to vault info output
  ([`8c74d6b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/8c74d6b7814f39a5b95beeb677c6eea34a5e34d4))

- **cli**: Add update reach and update groups to dependency graph output
  ([`a65ec74`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a65ec7473fe74a11b7f6e049d42efee88636d1ad))

- **cli**: Add vault market-detail command for single-market deep-dive
  ([`329116b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/329116bb7dff95acb1e2469fe73e54d63e2b5b01))

- **cli**: Add verbose/quiet, no-color, shell completion and alias help
  ([`4226b29`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/4226b29e10f6e5e2f876903141c94a56cf718965))

- **cli**: Per-market substrate decoders and vault name in info output
  ([`cba3e27`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/cba3e27509c73366af6d4ab0978ca0603ba66afa))

- **cli**: Show pending withdrawal requests and fix Morpho substrate display
  ([`599b1cf`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/599b1cfd8c9686b174cb3b5760391e23d9ca5e85))

- **cli**: Validate config schema, add versioning, narrow _safe_call exceptions
  ([`63111c7`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/63111c7f52c9692036504ec76521bedafd504852))

- **mcp**: Expose all CLI commands as MCP tools with detailed docstrings
  ([`8619dca`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/8619dcae884641f19ed172bf3dbd0318eaf76298))

### Refactoring

- **cli**: Positional vault address, remove default_vault, auto-save on info
  ([`85782d3`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/85782d38371b264b812fab73f2460b00f2b15dd4))

- **cli**: Split vault_cmd.py into focused modules
  ([`1d05c0a`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/1d05c0a2596c38755060af93f99e4626df1d3c33))

- **mcp**: Remove unnecessary __future__ annotations import
  ([`893daa1`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/893daa13fdcad9922b4ba904ef62cfe3e68ed210))

- **mcp**: Replace subprocess CLI calls with direct SDK imports
  ([`4418f93`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/4418f93312fd0cbe7771193457e6ce21d6842f9e))

### Testing

- Add tests for share price, ChainType, and _fetch_getsourcecode
  ([`55d0a14`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/55d0a14527e56b1805de683c1f7ab3d9a51159fd))


## v2.0.0 (2026-03-23)

### Bug Fixes

- Add missing mypy ignore for testcontainers import
  ([`492d0d3`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/492d0d32ccddce7c6d0c9c14e4d4afbcdab5f8e6))

- Install testing extra in CI workflows
  ([`9162941`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/9162941226136b6685071b3eb1365dcb242d1e15))

- Regenerate poetry.lock to match pyproject.toml
  ([`0d446b8`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/0d446b8829b14a23d5024c5cb0d6f38f1da8d123))

- Replace os.getenv with os.environ in tests to fix mypy str | None errors
  ([`3c8c959`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/3c8c959a11392c31b33969a82e8a9643ef3d0b4c))

- Resolve all mypy errors and add type checking to CI
  ([`5909d7a`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/5909d7aeb892ea9f3dac44bbecf652e122d62b0a))

- Resolve pylint warnings (unused vars, walrus operators, signature mismatch)
  ([`c6ed85b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/c6ed85b51678de19e6ee8fc90d0c6c1e898ca7e9))

- V2.0 cleanup — keyword-only args, naming, DRY readers, slots
  ([`4e085bc`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/4e085bc91d456a0f7aa37965f9741553b9c7e064))

- Wrap block number literals with BlockNumber type in tests
  ([`c0eb13b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/c0eb13b30e5e011bc2b7d6ec04745a6114e6a476))

### Chores

- Remove duplicate dead code files before v2.0
  ([`b121638`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/b12163872df045dfabc3d4fb11f7f66955bd722f))

### Continuous Integration

- Add skip-version-bump option to release workflow
  ([`54439a9`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/54439a94f02d52050a4e1a169df1d8cd5990361a))

### Documentation

- Add DeepWiki badge to README
  ([`99fc96e`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/99fc96eeb679145564e5834c1292f418ab9744c0))

- Add minimal docstrings to public API surface
  ([`0fd90e2`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/0fd90e2281350d80a0507c514bcc67d351ee4366))

- Add minimal docstrings to public API surface
  ([`4488317`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/44883174a75c4f8011e1459c1e3e7c013465ab74))

### Features

- Add edge-case validation and document test addresses
  ([`53e64c7`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/53e64c78850fb7b07d258f6672b6e771d53884d2))

- Add input validation for amounts and addresses on fuse methods
  ([`c91446c`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/c91446c1741119c9c8846427e2c922dd9e57c3cc))

- Add protocol-specific reader helpers for on-chain state queries
  ([`1cc48de`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/1cc48de8ecdf3156a6b81edda7f815a092704868))

- Add test coverage reporting to CI workflow
  ([`a267e80`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a267e8066c82488bdd85217e7302f60abbc80a9b))

- Add UniswapV3 event extraction utilities
  ([`afb407a`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/afb407adb371c18181bc18df8124d45a68eca29f))

- Decode EVM revert reasons in TransactionError
  ([`7c431e6`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/7c431e6c09c704964a4548dc5df786974f5fadfe))

- Sync __version__ with pyproject.toml via importlib.metadata
  ([`739c574`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/739c574336d5f10e26e8c254ae0497c8000a77b9))

- Sync IporFusionMarkets and Roles with Solidity contracts
  ([`23a3c8a`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/23a3c8a405ca069982c0cdf8066e8d95577c10f2))

- V2.0.0 — keyword-only args, public API cleanup, DRY refactoring
  ([`92f6377`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/92f63775bf2b9b8c6ce880ceed41d93e9b6b3756))

- V2.0.0 — keyword-only args, public API cleanup, DRY refactoring
  ([`5bdfc64`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/5bdfc64675b231e6e1f1fecf2a9fba17f25d9c5d))

### Refactoring

- Apply Amount NewType consistently in fuse method signatures
  ([`0096bdf`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/0096bdf1320bb04ea89036f9244ffde60efbde3b))

- Batch changes
  ([`e615937`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/e6159377d826d5a60a6a805b15cfaae269170413))

- Convert AnvilTestContainerStarter to context manager and use pytest fixtures
  ([`2b8a07a`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/2b8a07a227769800d79aa848b22f629a029a0eb6))

- Convert Price to dataclass and fix Period constants to return Period instances
  ([`915396c`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/915396ca737bb9f93e5b62c1ceebf0f3052e225a))

- Extract ContractWrapper base class from core contract classes
  ([`6203202`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/620320272921e848b5e5880a3cd2d8c026cd1443))

- Extract StakeFuse base class to deduplicate stake fuses
  ([`7c596aa`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/7c596aa7062a404a00d23a80a86e1e2a53830395))

- Make Web3Context public attributes private with property accessors
  ([`8bbef5f`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/8bbef5fec498c4d0874088fb09a50b9a3627ecc5))

- Make Web3Context.private_key a private attribute
  ([`dde0435`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/dde04354fdd28625fc3bd4020f523216ee8ef72e))

- Migrate all fuses to use Fuse._action_raw() for encoding
  ([`78793fe`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/78793feae2fda4cc204239acf1406d3e72ff501e))

- Move addresses.py from SDK to tests
  ([`093a12d`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/093a12df59cdc7de476c5861ee112c1014c5b4c1))

- Prepare API for v2.0 release
  ([`4a3b058`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/4a3b0580c68140cd88a2e2eb02ff76a3ce6e8522))

- Remove dead error classes from public API
  ([`23cbb82`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/23cbb82f1f95f0b80d9ab8d22b0861c37f536814))

- Remove dead pylint format config and fix BlockNumber type annotations
  ([`b59b264`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/b59b264f905a1e612a94fc60111368799c6ce04d))

- Remove markets/ abstraction layer in favor of direct fuse API
  ([`4ea0bc9`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/4ea0bc940a75141c8cc9480f077df5f92c27fbbf))

- Remove unused ERC20Token class from erc20.py
  ([`ecab344`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ecab344a0b24090f199d676f8eafda5eaf749d84))

- Rename Erc4626SupplyFuse to ERC4626SupplyFuse
  ([`83fb6e1`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/83fb6e111266687edb57794cf7a62c609ec32069))

- Replace bare int with domain NewTypes across public API
  ([`11478ea`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/11478eaf09ec9488b36c880b2eda41f204742c61))

- Replace tuple and dict returns with dataclasses
  ([`a169d07`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a169d07f30ab781ad126338dc2ed369b03d38267))

- Split FluidInstadappSupplyFuse into separate supply and staking fuses
  ([`ad9b679`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ad9b67978325571f0b75c4b683fa806ceda098ba))

- Split GearboxSupplyFuse into separate supply and staking fuses
  ([`2491bbd`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/2491bbda9d327481697cb08616f8f72edf3f3224))

- Unify typing to Python 3.10+ builtins (list, X | None)
  ([`aa6fa31`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/aa6fa31ac14ae25ad00db516a83feb9dd13b148f))

- Unify typing to Python 3.10+ builtins (list, X | None)
  ([`7e329d5`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/7e329d581a8d0420f4f13ebc93502b452fdd360e))

### Testing

- Add pytest-xdist for parallel test execution
  ([`74f19a4`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/74f19a4247873ec7f92c0b2d3f9092213dfbbce0))

- Add unit tests for core modules to raise coverage from 89% to 97%
  ([`372eb1c`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/372eb1c1415cc27ed38490d86c0b4f7dd1a8ca64))

- Add unit tests for fuse encoding (no Docker needed)
  ([`734c085`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/734c0850ee05ad86652fe4aa95953148289ffd5f))


## v0.24.0 (2026-03-03)


## v0.23.0 (2025-08-19)


## v0.22.0 (2025-08-11)


## v0.21.0 (2025-08-05)


## v0.20.0 (2025-07-24)


## v0.19.0 (2025-07-24)


## v0.18.0 (2025-06-12)


## v0.17.0 (2025-06-10)


## v0.16.0 (2025-06-06)

### Features

- Morpho Flash Loan
  ([`cb061d4`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/cb061d446b2e58b013d7549debaf6d0b0b39a32c))


## v0.15.0 (2025-06-03)

### Features

- Add Aave V3 Borrow
  ([`1229c0c`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/1229c0c9f7ff7b83610b13eff93ac4dcbbe67691))


## v0.14.0 (2025-05-05)

### Features

- Refactor
  ([`6b26f0b`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/6b26f0b9294d9d87ccaace2c47061b4faad80aee))


## v0.13.0 (2025-04-29)


## v0.12.0 (2025-03-17)


## v0.11.0 (2025-02-19)


## v0.10.0 (2025-02-07)


## v0.9.0 (2025-02-07)

### Features

- Aave_v3 improvements
  ([`824dc59`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/824dc5900afb1c49047bdab6c14b0aeeb370ea6d))

- Checksum addresses
  ([`f0beec3`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/f0beec3889b07bac0a172c22a34dfaaf8d247e36))

- Get_instant_withdrawal_fuses
  ([`9bb73e9`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/9bb73e9f6a0a9ca9ac5888e386daebf961283e66))

- Lazy loading
  ([`ab39cee`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ab39cee15283d5ae6d46533efe5ce339c690331d))

- Modify SDK to handle the new scheduled withdraw
  ([`dc9e4a6`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/dc9e4a643745dfa0697a0682944f3f6168964929))

- Optional withdraw manager
  ([`06081a1`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/06081a1a7cd1b7829611fe5d1c68b8b7c6e74b14))

- SDK - add support for Morpho blue
  ([`97a3b0d`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/97a3b0d001fd793385e5655d6dd782d3ba3e7b2a))

- Update foundry image
  ([`95e1323`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/95e1323ac2cc97c54093a06ab5ab545a77d1d4a3))


## v0.8.0 (2025-02-04)

### Features

- Update base fuses
  ([`23976da`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/23976daedd5ebbcddc2e7c96e0131e956c72917f))


## v0.7.0 (2024-12-30)

### Features

- Multichain support
  ([`89abd54`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/89abd5414d7d0ff126662f285f8d90545983fc8b))


## v0.6.0 (2024-12-20)

### Features

- Release funds
  ([`a8f6cfd`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/a8f6cfd63011c21f8e73219235857e45b7d3a91f))


## v0.5.0 (2024-12-10)

### Features

- Add new uniswap v3 new position fuse
  ([`0f2d6aa`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/0f2d6aa3972fbdbd88d1453e6eafee761acfb36d))

- Check vault
  ([`ca8d62e`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/ca8d62e83fa1c8915837625b6f329377fab84afb))

- Get accounts with roles
  ([`8896ee6`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/8896ee668abad5be71c21ed6af17bf2cda77abd6))

- Get_accounts_with_roles
  ([`b22a729`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/b22a7294e8d154041f5e1f930da462114d9660c3))


## v0.4.0 (2024-11-26)

### Features

- Anvil configuration
  ([`07f4559`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/07f455998665792ba1af5c2a4a1a650b520740a8))


## v0.3.0 (2024-11-21)

### Build System

- IL-4982 Add semantic versioning in release workflow
  ([#33](https://github.com/IPOR-Labs/ipor-fusion.py/pull/33),
  [`dd95b26`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/dd95b26ba8b52c044bb2223d1f79d5d305f9731f))

### Features

- Plasma Vault configuration provider
  ([`709d3b3`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/709d3b3ace7acc279abc2cd1c5d5372705677416))

- Plasma Vault System factory
  ([`94ec149`](https://github.com/IPOR-Labs/ipor-fusion.py/commit/94ec1496504fec72c5df36071c3de67bf4a2933d))


## v0.2.0 (2024-10-29)

- Initial Release
