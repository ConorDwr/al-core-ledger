// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";

/// @title AuditRegistry
/// @notice Stores one SHA-256 hash per loan application. The hash fingerprints the final credit memo,
///         valuation and underwriter approval, so the lending record can be verified later and cannot
///         be changed without detection.
/// @dev No personal data is stored. The application ID is a keccak256 hash of the Firestore document ID
///      and the audit hash is a SHA-256 digest. Each application can only be recorded once.
contract AuditRegistry is AccessControl {
    bytes32 public constant RECORDER_ROLE = keccak256("RECORDER_ROLE");

    struct AuditRecord {
        bytes32 hash; // SHA-256 of the canonical JSON bundle
        uint64 timestamp; // block time when it was recorded
        address recordedBy; // the settlement wallet that recorded it
    }

    mapping(bytes32 => AuditRecord) private _records;

    event AuditRecorded(
        bytes32 indexed applicationId,
        bytes32 indexed hash,
        address indexed recordedBy,
        uint64 timestamp
    );

    constructor() {
        _grantRole(DEFAULT_ADMIN_ROLE, msg.sender);
        _grantRole(RECORDER_ROLE, msg.sender);
    }

    /// @notice Record the audit hash for an application. Only the settlement service (RECORDER_ROLE).
    function record(bytes32 applicationId, bytes32 hash) external onlyRole(RECORDER_ROLE) {
        require(applicationId != bytes32(0), "Application ID required");
        require(hash != bytes32(0), "Hash required");
        require(_records[applicationId].timestamp == 0, "Already recorded");

        uint64 recorded_at = uint64(block.timestamp);
        _records[applicationId] = AuditRecord(hash, recorded_at, msg.sender);

        emit AuditRecorded(applicationId, hash, msg.sender, recorded_at);
    }

    /// @notice Read the stored record for an application.
    function getRecord(bytes32 applicationId) external view returns (AuditRecord memory) {
        require(_records[applicationId].timestamp != 0, "No record");
        return _records[applicationId];
    }

    function isRecorded(bytes32 applicationId) public view returns (bool) {
        return _records[applicationId].timestamp != 0;
    }

    /// @notice True only if the application is recorded and the supplied hash matches the stored one.
    function verify(bytes32 applicationId, bytes32 hash) external view returns (bool) {
        AuditRecord storage r = _records[applicationId];
        return r.timestamp != 0 && r.hash == hash;
    }
}
