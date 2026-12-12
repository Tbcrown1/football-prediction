
import { readFileSync } from "node:fs";
import { after, before, test } from "node:test";
import {
  initializeTestEnvironment,
  assertSucceeds,
  assertFails,
} from "@firebase/rules-unit-testing";
import {
  collection,
  doc,
  getDoc,
  getDocs,
  setDoc,
} from "firebase/firestore";

const PROJECT_ID = "demo-football-prediction";
const EMULATOR_HOST = "127.0.0.1";
const EMULATOR_PORT = 8080;

let testEnv;

before(async () => {
  const rules = readFileSync("../firestore.rules", "utf8");

  testEnv = await initializeTestEnvironment({
    projectId: PROJECT_ID,
    firestore: {
      host: EMULATOR_HOST,
      port: EMULATOR_PORT,
      rules,
    },
  });

  // Seed a published forecast using privileged test context.
  await testEnv.withSecurityRulesDisabled(async (context) => {
    const db = context.firestore();

    await setDoc(doc(db, "publishedForecasts", "security-test-forecast"), {
      homeTeam: "Test Home",
      awayTeam: "Test Away",
      exactScore: "2-1",
    });
  });
});

after(async () => {
  if (testEnv) {
    await testEnv.cleanup();
  }
});

test("Public users can read published forecasts", async () => {
  const db = testEnv.unauthenticatedContext().firestore();

  await assertSucceeds(
    getDoc(doc(db, "publishedForecasts", "security-test-forecast"))
  );

  await assertSucceeds(
    getDocs(collection(db, "publishedForecasts"))
  );
});

test("Public users cannot create or modify published forecasts", async () => {
  const db = testEnv.unauthenticatedContext().firestore();

  await assertFails(
    setDoc(doc(db, "publishedForecasts", "unauthorized-forecast"), {
      exactScore: "9-9",
    })
  );
});

test("Public users cannot read or write source snapshots", async () => {
  const db = testEnv.unauthenticatedContext().firestore();

  await assertFails(
    getDoc(doc(db, "source_snapshots", "private-test"))
  );

  await assertFails(
    setDoc(doc(db, "source_snapshots", "private-test"), {
      status: "unauthorized",
    })
  );
});

test("Public users cannot read or write match observations", async () => {
  const db = testEnv.unauthenticatedContext().firestore();

  await assertFails(
    getDoc(doc(db, "match_observations", "private-test"))
  );

  await assertFails(
    setDoc(doc(db, "match_observations", "private-test"), {
      match_id: "unauthorized",
    })
  );
});

test("Public users cannot read or write model evaluations", async () => {
  const db = testEnv.unauthenticatedContext().firestore();

  await assertFails(
    getDoc(doc(db, "model_evaluations", "private-test"))
  );

  await assertFails(
    setDoc(doc(db, "model_evaluations", "private-test"), {
      model: "unauthorized",
    })
  );
});
