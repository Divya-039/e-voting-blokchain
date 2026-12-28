import json
import os
from pathlib import Path

from web3 import Web3


class ChainError(Exception):
    """A user-displayable blockchain connection or transaction error."""


class ChainClient:
    def __init__(self, artifact_path):
        self.artifact_path = Path(artifact_path)
        self.rpc_url = os.environ.get("GANACHE_RPC_URL", "http://127.0.0.1:7545")
        self.web3 = Web3(Web3.HTTPProvider(self.rpc_url, request_kwargs={"timeout": 5}))
        self.contract = None
        self.admin = os.environ.get("GANACHE_ADMIN_ADDRESS")
        if self.artifact_path.is_file():
            try:
                artifact = json.loads(self.artifact_path.read_text(encoding="utf-8"))
                self.contract = self.web3.eth.contract(
                    address=Web3.to_checksum_address(artifact["address"]), abi=artifact["abi"]
                )
            except (OSError, ValueError, KeyError) as exc:
                raise ChainError(f"Invalid deployment artifact: {exc}") from exc

    def _ready(self):
        if not self.web3.is_connected():
            raise ChainError(f"Ganache is not reachable at {self.rpc_url}. Start the local chain.")
        if self.contract is None:
            raise ChainError("The contract is not deployed. Follow the deployment steps in README.md.")
        if self.admin is None:
            accounts = self.web3.eth.accounts
            if not accounts:
                raise ChainError("Ganache has no unlocked accounts.")
            self.admin = accounts[0]
        return self.web3.to_checksum_address(self.admin)

    def create_election(self, election_id, candidate_ids):
        admin = self._ready()
        try:
            tx_hash = self.contract.functions.createElection(
                election_id, candidate_ids
            ).transact({"from": admin})
            self._confirm(tx_hash)
        except Exception as exc:
            raise ChainError(f"Contract could not create the election: {exc}") from exc

    def set_election_active(self, election_id, is_active):
        admin = self._ready()
        try:
            tx_hash = self.contract.functions.setElectionActive(
                election_id, is_active
            ).transact({"from": admin})
            self._confirm(tx_hash)
        except Exception as exc:
            raise ChainError(f"Contract could not update the election: {exc}") from exc

    def cast_vote(self, election_id, candidate_id, nullifier):
        sender = self._ready()
        try:
            tx_hash = self.contract.functions.castVote(
                election_id, candidate_id, bytes.fromhex(nullifier[2:])
            ).transact({"from": sender})
            self._confirm(tx_hash)
            return self.web3.to_hex(tx_hash)
        except ChainError:
            raise
        except Exception as exc:
            raise ChainError(f"Vote transaction was rejected: {exc}") from exc

    def get_results(self, election_id, candidate_ids):
        self._ready()
        try:
            return {
                candidate_id: self.contract.functions.getVotes(election_id, candidate_id).call()
                for candidate_id in candidate_ids
            }
        except Exception as exc:
            raise ChainError(f"Could not read election totals: {exc}") from exc

    def _confirm(self, tx_hash):
        receipt = self.web3.eth.wait_for_transaction_receipt(tx_hash, timeout=30)
        if receipt.status != 1:
            raise ChainError("Ganache reported that the transaction failed.")
