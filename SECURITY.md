# Security

Bench Lab runs code written by AI models, so holes in how that code is contained matter most.

**Please don't open a public issue for a security problem.** Report it privately instead: on the repository's **Security**
tab, choose **Report a vulnerability**. Say what an attacker could do and how to repeat it.

This is a beta kept up in spare time. Only the latest version gets fixes, and there is no promised response time.

What counts:

- code from a model that reaches your files, a network, or anything outside its sandbox
- another website or computer that can use your Bench Lab or read your API keys
- answers or model names that run as code in the Bench Lab page

What is already known: programs share your computer's kernel, a page opened by hand can still send data over the network, a
program can fake its own test result, and Bench Lab has no login, so it shouldn't be opened to a network. The README explains [how code is contained](README.md#is-it-safe-to-run-code-that-a-model-wrote).
