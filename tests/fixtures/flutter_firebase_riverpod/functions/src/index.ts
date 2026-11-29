import * as functions from "firebase-functions";
import { onCall } from "firebase-functions/v2/https";
import { onDocumentCreated } from "firebase-functions/v2/firestore";
export const bookSlot = onCall(async (req) => { return {ok: true}; });
export const notifyDoctor = onDocumentCreated("users/{uid}/appointments/{id}", async (e) => {});
exports.legacyCleanup = functions.pubsub.schedule("every 24 hours").onRun(async () => {});
