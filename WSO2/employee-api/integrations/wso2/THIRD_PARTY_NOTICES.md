# Distribution notes

This project package includes newly authored integration configuration, helper source and its compiled extension JAR. It does not bundle WSO2 MI, PostgreSQL, Java, Chromium, Python or Mailpit runtime binaries. Docker obtains the selected public images when you start the project.

The custom JAR links against APIs supplied by the MI runtime; its source is in `java/`. Review the license and third-party notices of the exact WSO2 distribution and any separately selected support/update subscription. Python dependencies are enumerated with tested versions in `requirements.lock`.

The source and destination mocks and Camel assets are retained from the user's supplied project. Their prior notices and documentation remain in place.
