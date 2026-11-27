
import { readFileSync } from "node:fs";
import {
  initializeTestEnvironment,
  assertSucceeds,
  assertFails
} from "@firebase/rules-unit-testing";
import {
  doc,
  setDoc,
  updateDoc,
  deleteDoc,
  getDoc,
  serverTimestamp
} from "firebase/firestore";

const PROJECT_ID = "agentic-lender-be30f";

const testEnv = await initializeTestEnvironment({
  projectId: PROJECT_ID,
  firestore: {
    rules: readFileSync("firestore.rules", "utf8")
  }
});

const borrower = testEnv.authenticatedContext("borrower1", {
  role: "borrower"
}).firestore();

const otherBorrower = testEnv.authenticatedContext("borrower2", {
  role: "borrower"
}).firestore();

const broker = testEnv.authenticatedContext("broker1", {
  role: "broker"
}).firestore();

const otherBroker = testEnv.authenticatedContext("broker2", {
  role: "broker"
}).firestore();

const underwriter = testEnv.authenticatedContext("underwriter1", {
  role: "underwriter"
}).firestore();

const applicationId = "application1";
const otherApplicationId = "application2";

const message = {
  applicationId,
  ownerId: "borrower1",
  fromBorrower: true,
  senderId: "borrower1",
  senderName: "Test Borrower",
  text: "Hello, broker!",
  sentAt: serverTimestamp()
};

// Creates valid document metadata for an application.
function createDocumentMetadata(appId, ownerId, type = "photo_id") {
  return {
    applicationId: appId,
    ownerId,
    type,
    storagePath: `documents/${ownerId}/${appId}/test-file.jpg`,
    uploadedAt: serverTimestamp()
  };
}

try {
  await testEnv.clearFirestore();

  // Seed application data without applying security rules.
  await testEnv.withSecurityRulesDisabled(async (context) => {
    const db = context.firestore();

    await setDoc(doc(db, "applications", applicationId), {
      borrowerId: "borrower1",
      brokerId: "broker1",
      status: "Applied"
    });

    await setDoc(doc(db, "applications", otherApplicationId), {
      borrowerId: "borrower2",
      status: "Applied"
    });

    // Seed another borrower's metadata for the delete test.
    await setDoc(doc(db, "documents", "otherBorrowerDocument"), {
      ...createDocumentMetadata(otherApplicationId, "borrower2")
    });
  });

  // ---------- MESSAGING TESTS ----------

  const borrowerMessage = doc(borrower, "messages", "message1");
  const brokerMessage = doc(broker, "messages", "message2");

  console.log("Testing messaging security rules...\n");

  await assertSucceeds(setDoc(borrowerMessage, message));
  console.log("PASS: Borrower can message on their own application");

  await assertSucceeds(setDoc(brokerMessage, {
    ...message,
    senderId: "broker1",
    fromBorrower: false,
    senderName: "Test Broker",
    sentAt: serverTimestamp()
  }));
  console.log("PASS: Assigned broker can reply");

  await assertFails(setDoc(
    doc(otherBorrower, "messages", "message3"),
    { ...message, senderId: "borrower2" }
  ));
  console.log("PASS: Another borrower cannot send a message");

  await assertFails(setDoc(
    doc(otherBroker, "messages", "message4"),
    { ...message, senderId: "broker2", fromBorrower: false }
  ));
  console.log("PASS: Unassigned broker cannot send a message");

  await assertFails(updateDoc(borrowerMessage, {
    text: "Edited message"
  }));
  console.log("PASS: Messages cannot be edited");

  await assertFails(deleteDoc(borrowerMessage));
  console.log("PASS: Messages cannot be deleted");

  // ---------- DOCUMENT METADATA TESTS ----------

  console.log("\nTesting document metadata security rules...\n");

  const validDocument = doc(borrower, "documents", "document1");

  await assertSucceeds(setDoc(
    validDocument,
    createDocumentMetadata(applicationId, "borrower1")
  ));
  console.log("PASS: Borrower can create valid document metadata");

  await assertFails(setDoc(
    doc(otherBorrower, "documents", "document2"),
    createDocumentMetadata(applicationId, "borrower2")
  ));
  console.log("PASS: Borrower cannot create metadata for another application");

  await assertFails(setDoc(
    doc(borrower, "documents", "document3"),
    createDocumentMetadata(applicationId, "borrower1", "invalid_type")
  ));
  console.log("PASS: Invalid document types are rejected");

  await assertFails(setDoc(
    doc(borrower, "documents", "document4"),
    {
      ...createDocumentMetadata(applicationId, "borrower1"),
      extraField: "not allowed"
    }
  ));
  console.log("PASS: Unexpected metadata fields are rejected");

  await assertFails(setDoc(
    doc(borrower, "documents", "document5"),
    {
      ...createDocumentMetadata(applicationId, "borrower1"),
      storagePath: "documents/borrower2/application1/stolen.jpg"
    }
  ));
  console.log("PASS: Incorrect storage paths are rejected");

  await assertFails(updateDoc(validDocument, {
    type: "payslips"
  }));
  console.log("PASS: Document metadata cannot be edited");

  await assertFails(deleteDoc(
    doc(borrower, "documents", "otherBorrowerDocument")
  ));
  console.log("PASS: Borrower cannot delete another borrower's metadata");

  await assertSucceeds(deleteDoc(validDocument));
  console.log("PASS: Borrower can delete their own metadata");

  // ---------- USER PROFILE TESTS ----------

  console.log("\nTesting user profile security rules...\n");

  const profileRef = doc(borrower, "users", "borrower1");

  const testProfile = {
    fullName: "Test Borrower",
    email: "borrower@test.com",
    phone: "0830000000",
    dateOfBirth: "1990-01-01",
    address: "Sample Street, Cork",
    consentGiven: true,
    consentAt: serverTimestamp(),
    createdAt: serverTimestamp(),
    updatedAt: serverTimestamp()
  };

  // Valid profile creation.
  await assertSucceeds(setDoc(profileRef, testProfile));
  console.log("PASS: Borrower can create their own valid profile");

  // User cannot create another user's profile.
  await assertFails(setDoc(
    doc(otherBorrower, "users", "borrower1"),
    testProfile
  ));
  console.log("PASS: Borrower cannot create another user's profile");

  // Unexpected fields are rejected.
  await assertFails(setDoc(
    doc(borrower, "users", "borrower-extra"),
    {
      ...testProfile,
      sampleData: true
    }
  ));
  console.log("PASS: Unexpected profile fields are rejected");

  // Clients cannot assign themselves a role.
  await assertFails(setDoc(
    doc(borrower, "users", "borrower-role"),
    {
      ...testProfile,
      role: "underwriter"
    }
  ));
  console.log("PASS: Borrower cannot assign themselves a role");

  // Users can update their own profile.
  await assertSucceeds(updateDoc(profileRef, {
    fullName: "Updated Test Borrower",
    updatedAt: serverTimestamp()
  }));
  console.log("PASS: Borrower can update their own profile");

  // Users cannot change their original consent.
  await assertFails(updateDoc(profileRef, {
    consentGiven: false,
    updatedAt: serverTimestamp()
  }));
  console.log("PASS: Borrower cannot change their consent record");

  // Users cannot delete their profile.
  await assertFails(deleteDoc(profileRef));
  console.log("PASS: Borrower cannot delete their profile");

  
  // ---------- SUPPORT TICKET TESTS ----------

  console.log("\nTesting support ticket security rules...\n");

  const ticketRef = doc(borrower, "supportTickets", "ticket1");

  const testTicket = {
    ownerId: "borrower1",
    reference: "AL-TEST-001",
    topic: "Application",
    subject: "Application query",
    message: "I need help with my application.",
    replyEmail: "borrower@test.com",
    status: "Open",
    createdAt: serverTimestamp()
  };

  // Borrower can create their own ticket.
  await assertSucceeds(setDoc(ticketRef, testTicket));
  console.log("PASS: Borrower can create their own support ticket");

  // Borrower cannot create a ticket for another user.
  await assertFails(setDoc(
    doc(borrower, "supportTickets", "ticket2"),
    { ...testTicket, ownerId: "borrower2" }
  ));
  console.log("PASS: Borrower cannot create a ticket for another user");

  // Unexpected fields are rejected.
  await assertFails(setDoc(
    doc(borrower, "supportTickets", "ticket3"),
    { ...testTicket, admin: true }
  ));
  console.log("PASS: Unexpected ticket fields are rejected");

  // Tickets must start with Open status.
  await assertFails(setDoc(
    doc(borrower, "supportTickets", "ticket4"),
    { ...testTicket, status: "Closed" }
  ));
  console.log("PASS: Tickets cannot be submitted with a different status");

  // Borrower can read their own ticket.
  await assertSucceeds(getDoc(ticketRef));
  console.log("PASS: Borrower can read their own ticket");

  // Another borrower cannot read the ticket.
  await assertFails(getDoc(
    doc(otherBorrower, "supportTickets", "ticket1")
  ));
  console.log("PASS: Borrower cannot read another user's ticket");

  // Underwriters can read tickets.
  await assertSucceeds(getDoc(
    doc(underwriter, "supportTickets", "ticket1")
  ));
  console.log("PASS: Underwriter can read support tickets");

  // Brokers cannot read tickets.
  await assertFails(getDoc(
    doc(broker, "supportTickets", "ticket1")
  ));
  console.log("PASS: Broker cannot read support tickets");

  // Clients cannot edit or delete tickets.
  await assertFails(updateDoc(ticketRef, {
    status: "Closed"
  }));
  console.log("PASS: Borrower cannot edit a support ticket");

  await assertFails(deleteDoc(ticketRef));
  console.log("PASS: Borrower cannot delete a support ticket");

  
  // ---------- REVIEW TESTS ----------

  console.log("\nTesting review security rules...\n");

  const reviewRef = doc(borrower, "reviews", "review1");

  const testReview = {
    ownerId: "borrower1",
    stars: 5,
    comment: "Excellent service!",
    createdAt: serverTimestamp()
  };

  // Borrower can create their own review.
  await assertSucceeds(setDoc(reviewRef, testReview));
  console.log("PASS: Borrower can create their own review");

  // Borrower cannot create a review for another user.
  await assertFails(setDoc(
    doc(borrower, "reviews", "review2"),
    { ...testReview, ownerId: "borrower2" }
  ));
  console.log("PASS: Borrower cannot create a review for another user");

  // Stars must be between 1 and 5.
  await assertFails(setDoc(
    doc(borrower, "reviews", "review3"),
    { ...testReview, stars: 0 }
  ));
  console.log("PASS: Reviews cannot have fewer than 1 star");

  await assertFails(setDoc(
    doc(borrower, "reviews", "review4"),
    { ...testReview, stars: 6 }
  ));
  console.log("PASS: Reviews cannot have more than 5 stars");

  // Stars must be an integer.
  await assertFails(setDoc(
    doc(borrower, "reviews", "review5"),
    { ...testReview, stars: 4.5 }
  ));
  console.log("PASS: Review stars must be an integer");

  // Unexpected fields are rejected.
  await assertFails(setDoc(
    doc(borrower, "reviews", "review6"),
    { ...testReview, admin: true }
  ));
  console.log("PASS: Unexpected review fields are rejected");

  // Borrower can read their own review.
  await assertSucceeds(getDoc(reviewRef));
  console.log("PASS: Borrower can read their own review");

  // Other borrowers cannot read the review.
  await assertFails(getDoc(
    doc(otherBorrower, "reviews", "review1")
  ));
  console.log("PASS: Borrower cannot read another user's review");

  // Underwriters can read reviews.
  await assertSucceeds(getDoc(
    doc(underwriter, "reviews", "review1")
  ));
  console.log("PASS: Underwriter can read reviews");

  // Brokers cannot read reviews.
  await assertFails(getDoc(
    doc(broker, "reviews", "review1")
  ));
  console.log("PASS: Broker cannot read reviews");

  // Reviews cannot be edited or deleted.
  await assertFails(updateDoc(reviewRef, {
    stars: 1
  }));
  console.log("PASS: Borrower cannot edit a review");

  await assertFails(deleteDoc(reviewRef));
  console.log("PASS: Borrower cannot delete a review");

  console.log("\nAll messaging, document, profile, support ticket and review security tests passed!");

} finally {
  await testEnv.cleanup();
}
