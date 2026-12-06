#!/usr/bin/env node
import * as cdk from "aws-cdk-lib";
import { HealthsyncStack } from "../lib/healthsync-stack";

const app = new cdk.App();
new HealthsyncStack(app, "Healthsync", {
  env: {
    account: process.env.CDK_DEFAULT_ACCOUNT,
    region: process.env.CDK_DEFAULT_REGION ?? "us-east-1",
  },
  githubRepo: app.node.tryGetContext("githubRepo"),
  githubBranch: app.node.tryGetContext("githubBranch"),
  githubImmutableRepo: app.node.tryGetContext("githubImmutableRepo"),
  createGithubOidcProvider: app.node.tryGetContext("createGithubOidcProvider") !== false,
  domain: app.node.tryGetContext("domain"),
  emailDomain: app.node.tryGetContext("emailDomain"),
});
