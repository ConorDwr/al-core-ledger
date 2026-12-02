const { expect } = require("chai");
const { ethers } = require("hardhat");
const { loadFixture } = require("@nomicfoundation/hardhat-toolbox/network-helpers");

describe("LoanNote", function () {
  const borrower_id = ethers.keccak256(ethers.toUtf8Bytes("salt:firebase-uid-123"));
  const principal = 30000000n; // 300,000.00 EUR in cents
  const apr_bps = 400; // 4.00%
  const term_months = 300; // 25 years

  const loan_state = { Approved: 0, Funded: 1, Closed: 2 };

  async function deploy_fixture() {
    const [admin, minter, stranger, bank] = await ethers.getSigners();
    const loan_note = await (await ethers.getContractFactory("LoanNote")).deploy();
    await loan_note.waitForDeployment();

    const MINTER_ROLE = await loan_note.MINTER_ROLE();
    await loan_note.grantRole(MINTER_ROLE, minter.address);

    return { loan_note, admin, minter, stranger, bank, MINTER_ROLE };
  }

  async function mint_one(loan_note, minter, bank) {
    return loan_note
      .connect(minter)
      .mintLoan(bank.address, borrower_id, principal, apr_bps, term_months);
  }

  describe("Deployment and roles", function () {
    it("gives the deployer the admin and minter roles", async function () {
      const { loan_note, admin, MINTER_ROLE } = await loadFixture(deploy_fixture);
      expect(await loan_note.hasRole(MINTER_ROLE, admin.address)).to.equal(true);
      expect(await loan_note.hasRole(await loan_note.DEFAULT_ADMIN_ROLE(), admin.address)).to.equal(true);
    });

    it("supports the ERC-721 interface", async function () {
      const { loan_note } = await loadFixture(deploy_fixture);
      expect(await loan_note.supportsInterface("0x80ac58cd")).to.equal(true);
    });
  });

  describe("Minting", function () {
    it("mints a note with the correct loan data", async function () {
      const { loan_note, minter, bank } = await loadFixture(deploy_fixture);
      await mint_one(loan_note, minter, bank);

      const loan = await loan_note.getLoan(1);
      expect(loan.principalCents).to.equal(principal);
      expect(loan.aprBps).to.equal(apr_bps);
      expect(loan.termMonths).to.equal(term_months);
      expect(loan.borrowerId).to.equal(borrower_id);
      expect(loan.state).to.equal(loan_state.Approved);
      expect(await loan_note.ownerOf(1)).to.equal(bank.address);
    });

    it("emits a LoanMinted event", async function () {
      const { loan_note, minter, bank } = await loadFixture(deploy_fixture);
      await expect(mint_one(loan_note, minter, bank))
        .to.emit(loan_note, "LoanMinted")
        .withArgs(1, borrower_id, principal, apr_bps, term_months);
    });

    it("increments token IDs", async function () {
      const { loan_note, minter, bank } = await loadFixture(deploy_fixture);
      await mint_one(loan_note, minter, bank);
      await mint_one(loan_note, minter, bank);
      expect(await loan_note.ownerOf(2)).to.equal(bank.address);
    });

    it("rejects minting from an account without MINTER_ROLE", async function () {
      const { loan_note, stranger, bank } = await loadFixture(deploy_fixture);
      await expect(
        loan_note.connect(stranger).mintLoan(bank.address, borrower_id, principal, apr_bps, term_months)
      ).to.be.revertedWithCustomError(loan_note, "AccessControlUnauthorizedAccount");
    });

    it("rejects invalid loan terms", async function () {
      const { loan_note, minter, bank } = await loadFixture(deploy_fixture);
      const mint = (id, p, apr, term) =>
        loan_note.connect(minter).mintLoan(bank.address, id, p, apr, term);

      await expect(mint(ethers.ZeroHash, principal, apr_bps, term_months)).to.be.revertedWith("Borrower ID required");
      await expect(mint(borrower_id, 0, apr_bps, term_months)).to.be.revertedWith("Principal must be greater than 0");
      await expect(mint(borrower_id, principal, 0, term_months)).to.be.revertedWith("APR must be between 1 and 10000 bps");
      await expect(mint(borrower_id, principal, 10001, term_months)).to.be.revertedWith("APR must be between 1 and 10000 bps");
      await expect(mint(borrower_id, principal, apr_bps, 0)).to.be.revertedWith("Term must be greater than 0");
    });
  });

  describe("Lifecycle state", function () {
    it("moves Approved -> Funded -> Closed and emits events", async function () {
      const { loan_note, minter, bank } = await loadFixture(deploy_fixture);
      await mint_one(loan_note, minter, bank);

      await expect(loan_note.connect(minter).updateState(1, loan_state.Funded))
        .to.emit(loan_note, "LoanStateChanged")
        .withArgs(1, loan_state.Approved, loan_state.Funded);
      expect((await loan_note.getLoan(1)).state).to.equal(loan_state.Funded);

      await loan_note.connect(minter).updateState(1, loan_state.Closed);
      expect((await loan_note.getLoan(1)).state).to.equal(loan_state.Closed);
    });

    it("rejects skipping a state", async function () {
      const { loan_note, minter, bank } = await loadFixture(deploy_fixture);
      await mint_one(loan_note, minter, bank);
      await expect(loan_note.connect(minter).updateState(1, loan_state.Closed)).to.be.revertedWith(
        "Invalid state transition"
      );
    });

    it("rejects moving past Closed", async function () {
      const { loan_note, minter, bank } = await loadFixture(deploy_fixture);
      await mint_one(loan_note, minter, bank);
      await loan_note.connect(minter).updateState(1, loan_state.Funded);
      await loan_note.connect(minter).updateState(1, loan_state.Closed);
      await expect(loan_note.connect(minter).updateState(1, loan_state.Closed)).to.be.revertedWith(
        "Invalid state transition"
      );
    });

    it("rejects state changes from an account without MINTER_ROLE", async function () {
      const { loan_note, minter, stranger, bank } = await loadFixture(deploy_fixture);
      await mint_one(loan_note, minter, bank);
      await expect(
        loan_note.connect(stranger).updateState(1, loan_state.Funded)
      ).to.be.revertedWithCustomError(loan_note, "AccessControlUnauthorizedAccount");
    });

    it("rejects reading or updating a token that does not exist", async function () {
      const { loan_note, minter } = await loadFixture(deploy_fixture);
      await expect(loan_note.getLoan(99)).to.be.revertedWithCustomError(loan_note, "ERC721NonexistentToken");
      await expect(loan_note.connect(minter).updateState(99, loan_state.Funded)).to.be.revertedWithCustomError(
        loan_note,
        "ERC721NonexistentToken"
      );
    });
  });
});
