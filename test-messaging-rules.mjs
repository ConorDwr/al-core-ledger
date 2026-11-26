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

const applicationId = "application1";

const message = {
  applicationId,
  ownerId: "borrower1",
  fromBorrower: true,
  senderId: "borrower1",
  senderName: "Test Borrower",
  text: "Hello, broker!",
  sentAt: serverTimestamp()
};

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
  });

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

  console.log("\nAll messaging security tests passed!");

} finally {
  await testEnv.cleanup();
}
