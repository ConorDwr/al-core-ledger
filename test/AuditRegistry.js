const crypto = require("crypto");
const { expect } = require("chai");
const { ethers } = require("hardhat");
const { loadFixture } = require("@nomicfoundation/hardhat-toolbox/network-helpers");
const { anyValue } = require("@nomicfoundation/hardhat-chai-matchers/withArgs");

describe("AuditRegistry", function () {
  // The application ID on-chain is a keccak256 hash of the Firestore document ID
  const app_id = ethers.keccak256(ethers.toUtf8Bytes("sample-AL-1042"));
  const hash_a = "0x" + "11".repeat(32);
  const hash_b = "0x" + "22".repeat(32);

  async function deploy_fixture() {
    const [admin, recorder, stranger] = await ethers.getSigners();
    const registry = await (await ethers.getContractFactory("AuditRegistry")).deploy();
    await registry.waitForDeployment();

    const RECORDER_ROLE = await registry.RECORDER_ROLE();
    await registry.grantRole(RECORDER_ROLE, recorder.address);

    return { registry, admin, recorder, stranger, RECORDER_ROLE };
  }

  describe("Deployment and roles", function () {
    it("gives the deployer the admin and recorder roles", async function () {
      const { registry, admin, RECORDER_ROLE } = await loadFixture(deploy_fixture);
      expect(await registry.hasRole(RECORDER_ROLE, admin.address)).to.equal(true);
      expect(await registry.hasRole(await registry.DEFAULT_ADMIN_ROLE(), admin.address)).to.equal(true);
    });

    it("lets the admin give the recorder role to a settlement wallet", async function () {
      const { registry, stranger, RECORDER_ROLE } = await loadFixture(deploy_fixture);
      await registry.grantRole(RECORDER_ROLE, stranger.address);
      await expect(registry.connect(stranger).record(app_id, hash_a)).to.emit(registry, "AuditRecorded");
    });
  });

  describe("Recording", function () {
    it("stores the hash, timestamp and recorder", async function () {
      const { registry, recorder } = await loadFixture(deploy_fixture);
      const tx = await registry.connect(recorder).record(app_id, hash_a);
      const receipt = await tx.wait();
      const block = await ethers.provider.getBlock(receipt.blockNumber);

      const rec = await registry.getRecord(app_id);
      expect(rec.hash).to.equal(hash_a);
      expect(rec.timestamp).to.equal(block.timestamp);
      expect(rec.recordedBy).to.equal(recorder.address);
    });

    it("emits an AuditRecorded event", async function () {
      const { registry, recorder } = await loadFixture(deploy_fixture);
      await expect(registry.connect(recorder).record(app_id, hash_a))
        .to.emit(registry, "AuditRecorded")
        .withArgs(app_id, hash_a, recorder.address, anyValue);
    });

    it("rejects recording from an account without RECORDER_ROLE", async function () {
      const { registry, stranger } = await loadFixture(deploy_fixture);
      await expect(registry.connect(stranger).record(app_id, hash_a)).to.be.revertedWithCustomError(
        registry,
        "AccessControlUnauthorizedAccount"
      );
    });

    it("rejects a second record for the same application", async function () {
      const { registry, recorder } = await loadFixture(deploy_fixture);
      await registry.connect(recorder).record(app_id, hash_a);
      await expect(registry.connect(recorder).record(app_id, hash_b)).to.be.revertedWith("Already recorded");
      expect((await registry.getRecord(app_id)).hash).to.equal(hash_a);
    });

    it("rejects an empty application ID or empty hash", async function () {
      const { registry, recorder } = await loadFixture(deploy_fixture);
      await expect(registry.connect(recorder).record(ethers.ZeroHash, hash_a)).to.be.revertedWith(
        "Application ID required"
      );
      await expect(registry.connect(recorder).record(app_id, ethers.ZeroHash)).to.be.revertedWith("Hash required");
    });
  });

  describe("Reading and verifying", function () {
    it("reports whether an application is recorded", async function () {
      const { registry, recorder } = await loadFixture(deploy_fixture);
      expect(await registry.isRecorded(app_id)).to.equal(false);
      await registry.connect(recorder).record(app_id, hash_a);
      expect(await registry.isRecorded(app_id)).to.equal(true);
    });

    it("rejects reading a record that does not exist", async function () {
      const { registry } = await loadFixture(deploy_fixture);
      await expect(registry.getRecord(app_id)).to.be.revertedWith("No record");
    });

    it("verifies a matching hash", async function () {
      const { registry, recorder } = await loadFixture(deploy_fixture);
      await registry.connect(recorder).record(app_id, hash_a);
      expect(await registry.verify(app_id, hash_a)).to.equal(true);
    });

    it("does not verify a different hash", async function () {
      const { registry, recorder } = await loadFixture(deploy_fixture);
      await registry.connect(recorder).record(app_id, hash_a);
      expect(await registry.verify(app_id, hash_b)).to.equal(false);
    });

    it("does not verify an application that was never recorded", async function () {
      const { registry } = await loadFixture(deploy_fixture);
      expect(await registry.verify(app_id, hash_a)).to.equal(false);
    });
  });

  describe("Tamper detection", function () {
    it("detects a change to the credit memo, valuation or approval", async function () {
      const { registry, recorder } = await loadFixture(deploy_fixture);

      // The settlement service hashes a canonical JSON bundle with SHA-256
      const sha256 = (bundle) => "0x" + crypto.createHash("sha256").update(JSON.stringify(bundle)).digest("hex");
      const bundle = {
        application_id: "sample-AL-1042",
        valuation: 372000,
        decision: "Approve",
        credit_memo: "Meets Central Bank limits.",
      };

      await registry.connect(recorder).record(app_id, sha256(bundle));
      expect(await registry.verify(app_id, sha256(bundle))).to.equal(true);

      const tampered = { ...bundle, valuation: 472000 };
      expect(await registry.verify(app_id, sha256(tampered))).to.equal(false);
    });
  });
});
