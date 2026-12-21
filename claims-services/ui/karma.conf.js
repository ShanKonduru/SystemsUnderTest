// Karma configuration file, see link for more information
// https://karma-runner.github.io/1.0/config/configuration-file.html

// HC_JUNIT_DIR (optional): also write JUnit XML there, for a CI test report.
const junitDir = process.env.HC_JUNIT_DIR;

module.exports = function (config) {
  config.set({
    basePath: '',
    frameworks: ['jasmine'],
    plugins: [
      require('karma-jasmine'),
      require('karma-chrome-launcher'),
      require('karma-jasmine-html-reporter'),
      require('karma-coverage'),
      require('karma-junit-reporter'),
    ],
    junitReporter: {
      outputDir: junitDir || '.',
      outputFile: 'karma-ui.xml',
      useBrowserName: false,
      suite: 'Angular UI',
    },
    client: {
      jasmine: {
        // you can add configuration options for Jasmine here
        // the possible options are listed at https://jasmine.github.io/api/edge/Configuration.html
        // for example, you can disable the random execution with `random: false`
        // or set a specific seed with `seed: 4321`
      },
    },
    jasmineHtmlReporter: {
      suppressAll: true // removes the duplicated traces
    },
    coverageReporter: {
      dir: require('path').join(__dirname, './coverage/claimsui'),
      subdir: '.',
      reporters: [
        { type: 'html' },
        { type: 'text-summary' }
      ]
    },
    reporters: junitDir ? ['progress', 'kjhtml', 'junit'] : ['progress', 'kjhtml'],
    browsers: ['Chrome'],
    customLaunchers: {
      // npm run test:ci. Headless Chrome started from an elevated (admin) shell never connects
      // with its sandbox on, so a test run as admin timed out. The tests only load local
      // code, so running without the sandbox is safe here.
      ChromeHeadlessCI: {
        base: 'ChromeHeadless',
        flags: ['--no-sandbox', '--disable-gpu', '--disable-dev-shm-usage'],
      },
    },
    captureTimeout: 120000,
    restartOnFileChange: true
  });
};
