# 0016: How the risk model runs

Date: 22 December 2026

## The service reads a plain JSON file

LightGBM trains the model. The service does not use LightGBM. It reads the finished trees from `src/tillkeeper/risk/payment-risk.json` with about 100 lines of our own code.

Our plan was ONNX Runtime, a common program for running trained models. We chose plain JSON instead:

- **It cannot run code.** The file holds only numbers, and the reader refuses a broken file. The payment service gets no new library.
- **It gives exactly the same score** as LightGBM. A test compares them.
- **It explains itself.** The same trees show which number raised the risk, and that gives the reasons.

We would switch to ONNX Runtime if we ever ship a neural network, or if scoring takes too much of the time.

## Every payment is scored twice

Once as the agent describes it, and once without anything that is only somebody's word: the task, the web address, the quote, the seller's name and where the payee came from. **The higher score counts.**

So the trust rule does not depend on training. A claim can raise the risk. It can never bring it below what the plain facts give. A test tries this on the live model with many made-up claims.

An agent's praise ("delivered") changes nothing for the same reason. A complaint can only raise the risk of that payee.

## The model remembers only what was let through

The service keeps a small memory for each agent, and updates it in the same step that sets the money aside. A payment that was stopped teaches the model nothing, so an attacker cannot make a new payee look normal by trying it often.

Training builds the same memory with the same code. A test sends the same payments through both and compares every number.

## If the model fails

The exact rules still run, and the decision says `"scored_by": "rules"`. An owner can also let the model only watch, with `[risk] act = false`.

## A security hole in the training library

LightGBM up to version 4.7.0 can be attacked with a harmful model file ([CVE-2026-92786](https://osv.dev/vulnerability/GHSA-fhjh-xqqj-cjf5)). There is no fixed version yet. **It does not reach us:** we train in memory and never open a LightGBM model file. `make audit` leaves out exactly this one hole, and a test fails if any of our code starts to open such a file. Remove the exception when a fixed version is out.

## No model server yet

The plan was MLflow, a tool that keeps old versions of models. For now git does that: the file has a version number, and the same code and seeds give the same file. Milestone 12 adds retraining, and we will look at this again then.
