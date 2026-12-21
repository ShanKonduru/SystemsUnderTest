// Unit tests for the X12 tokenizer and the 837P reader - DESIGN.md sections 6.4.1 and 6.4.2.
#include <gtest/gtest.h>

#include "edi837.h"
#include "edi_test_files.h"
#include "x12.h"

using namespace hc;
using namespace hctest::edi;

namespace {

edi::ReadResult ReadOne(const Claim& c) { return edi::Read837(File({c})); }

std::string FileCode(const std::string& text, int max_claims = 5000) {
    const auto r = edi::Read837(text, edi::ReadOptions{max_claims});
    return r.file_error ? r.file_error->code : "";
}

std::string ClaimCode(const Claim& c) {
    const auto r = ReadOne(c);
    EXPECT_FALSE(r.file_error) << r.file_error->detail;
    EXPECT_EQ(r.claims.size(), 1u);
    return r.claims.empty() ? "?" : r.claims[0].error_code;
}

std::string Replace(std::string s, const std::string& from, const std::string& to) {
    const auto pos = s.find(from);
    EXPECT_NE(pos, std::string::npos) << from;
    return pos == std::string::npos ? s : s.replace(pos, from.size(), to);
}

}  // namespace

// --- tokenizer -------------------------------------------------------------------------------

TEST(X12Tokenize, DelimitersComeFromTheIsa) {
    const std::string text = Isa("000000007", '|', '>', '!') + "#GS|HC#";
    const auto r = x12::Tokenize(text);
    ASSERT_FALSE(r.error) << r.error->detail;
    EXPECT_EQ(r.interchange->delimiters.element, '|');
    EXPECT_EQ(r.interchange->delimiters.component, '>');
    EXPECT_EQ(r.interchange->delimiters.repetition, '!');
    EXPECT_EQ(r.interchange->delimiters.segment, '#');
    ASSERT_EQ(r.interchange->segments.size(), 2u);
    EXPECT_EQ(r.interchange->segments[0].Elem(13), "000000007");
    EXPECT_EQ(r.interchange->segments[1].id(), "GS");
    EXPECT_EQ(r.interchange->segments[1].number, 2);
}

TEST(X12Tokenize, CrLfAroundSegmentsIsIgnored) {
    const std::string one_line = File(std::vector<Claim>{Claim{}}, Envelope{.terminator = "~"});
    const std::string crlf = File(std::vector<Claim>{Claim{}}, Envelope{.terminator = "~\r\n"});
    const auto a = x12::Tokenize(one_line);
    const auto b = x12::Tokenize(crlf);
    ASSERT_FALSE(a.error);
    ASSERT_FALSE(b.error);
    ASSERT_EQ(a.interchange->segments.size(), b.interchange->segments.size());
    for (std::size_t i = 0; i < a.interchange->segments.size(); ++i) {
        EXPECT_EQ(a.interchange->segments[i].elements, b.interchange->segments[i].elements);
    }
}

TEST(X12Tokenize, ElemPastTheEndIsEmpty) {
    const auto r = x12::Tokenize(Isa() + "~LX*1~");
    ASSERT_FALSE(r.error);
    EXPECT_EQ(r.interchange->segments[1].Elem(1), "1");
    EXPECT_EQ(r.interchange->segments[1].Elem(7), "");
}

TEST(X12Tokenize, F001NotAnInterchange) {
    EXPECT_EQ(x12::Tokenize("").error->code, "F001");
    EXPECT_EQ(x12::Tokenize("GS*HC~").error->code, "F001");
    EXPECT_EQ(x12::Tokenize("ISA*00*  ~").error->code, "F001") << "shorter than 106 characters";
    std::string narrow = Isa();
    narrow.replace(narrow.find("SUBMITTER01    "), 15, "SUBMITTER01   *");  // ISA06 14 wide, one element too many
    EXPECT_EQ(x12::Tokenize(narrow + "~").error->code, "F001");
    std::string wide = Isa();
    wide.replace(wide.find("*261105*"), 8, "*2611050");  // ISA09 7 wide, ISA10 merged
    EXPECT_EQ(x12::Tokenize(wide + "~").error->code, "F001");
}

TEST(X12Tokenize, F001DelimitersMustBeDistinct) {
    const auto r = x12::Tokenize(Isa("000000001", '*', '*') + "~");
    ASSERT_TRUE(r.error);
    EXPECT_EQ(r.error->code, "F001");
    EXPECT_EQ(x12::Tokenize(Isa() + "A").error->code, "F001") << "a letter cannot terminate segments";
}

TEST(X12Tokenize, F008NonPrintableBytes) {
    std::string text = File(std::vector<Claim>{Claim{}});
    auto bad = text;
    bad[200] = '\x01';
    EXPECT_EQ(x12::Tokenize(bad).error->code, "F008");
    bad = text;
    bad[200] = static_cast<char>(0xE9);  // Latin-1 e acute
    const auto r = x12::Tokenize(bad);
    ASSERT_TRUE(r.error);
    EXPECT_EQ(r.error->code, "F008");
    EXPECT_NE(r.error->detail.find("0xe9"), std::string::npos) << r.error->detail;
    EXPECT_NE(r.error->detail.find("offset 200"), std::string::npos) << r.error->detail;
}

TEST(X12Tokenize, F006BadSegmentId) {
    const auto r = x12::Tokenize(Isa() + "~GS*HC~lx*1~");
    ASSERT_TRUE(r.error);
    EXPECT_EQ(r.error->code, "F006");
    EXPECT_EQ(r.error->segment, 3);
}

TEST(X12Components, Split) {
    EXPECT_EQ(x12::Components("HC:99213", ':'), (std::vector<std::string>{"HC", "99213"}));
    EXPECT_EQ(x12::Components("J069", ':'), (std::vector<std::string>{"J069"}));
    EXPECT_EQ(x12::Components("", ':'), (std::vector<std::string>{""}));
}

// --- helpers ---------------------------------------------------------------------------------

TEST(Edi837Helpers, ParseCentsWithoutFloatingPoint) {
    EXPECT_EQ(edi::ParseCents("150"), 15000);
    EXPECT_EQ(edi::ParseCents("150.5"), 15050);
    EXPECT_EQ(edi::ParseCents("150.05"), 15005);
    EXPECT_EQ(edi::ParseCents("0.01"), 1);
    EXPECT_EQ(edi::ParseCents("0"), 0);
    EXPECT_EQ(edi::ParseCents("1234567890123.99"), 123456789012399);
    for (const char* bad : {"", "-1", "+1", "1.234", "1.", ".5", "1e3", "12a", " 1", "1,000", "12345678901234"}) {
        EXPECT_FALSE(edi::ParseCents(bad).has_value()) << bad;
    }
}

TEST(Edi837Helpers, IcdGetsItsDot) {
    EXPECT_EQ(edi::IcdWithDot("J069"), "J06.9");
    EXPECT_EQ(edi::IcdWithDot("E1165"), "E11.65");
    EXPECT_EQ(edi::IcdWithDot("R51"), "R51");
    EXPECT_EQ(edi::IcdWithDot("J06.9"), "J06.9");
}

// --- the design example and the field mapping -----------------------------------------------

TEST(Edi837, DesignExampleMapsToTheWorkedExampleClaim) {
    const auto r = edi::Read837(kDesignExample);
    ASSERT_FALSE(r.file_error) << r.file_error->detail;
    EXPECT_EQ(r.interchange_control, "000000001");
    ASSERT_EQ(r.claims.size(), 1u);
    const auto& c = r.claims[0];
    ASSERT_TRUE(c.ok()) << c.error_code << " " << c.error_detail;
    EXPECT_EQ(c.seq, 1);
    EXPECT_EQ(c.segment, 11);
    EXPECT_EQ(c.claim_id, "CLM-000123");
    EXPECT_EQ(c.fields->claim_id, "CLM-000123");
    EXPECT_EQ(c.fields->patient_id, "P-1001");
    EXPECT_EQ(c.fields->provider_npi, "1234567893");
    EXPECT_EQ(c.fields->payer_code, "PAYER-A");
    EXPECT_EQ(c.fields->service_date, "20261105");
    EXPECT_EQ(c.fields->cpt_code, "99213");
    EXPECT_EQ(c.fields->icd10_code, "J06.9");
    EXPECT_EQ(c.fields->units, 1);
    EXPECT_EQ(c.fields->billed_amount_cents, 15000);
}

TEST(Edi837, OneLineFileReadsTheSame) {
    std::string one_line = kDesignExample;
    std::erase(one_line, '\n');
    const auto r = edi::Read837(one_line);
    ASSERT_FALSE(r.file_error);
    ASSERT_TRUE(r.claims.at(0).ok());
}

TEST(Edi837, RenderingProviderWinsOverBillingProvider) {
    Claim c;
    c.extra = {"NM1*82*1*SMITH*JANE****XX*1987654320"};
    const auto r = ReadOne(c);
    ASSERT_TRUE(r.claims.at(0).ok());
    EXPECT_EQ(r.claims[0].fields->provider_npi, "1987654320");
}

TEST(Edi837, ClaimLevelDateIsUsedWhenTheLineHasNone) {
    Claim c;
    c.claim_level_date = true;
    c.date = "20261020";
    const auto r = ReadOne(c);
    ASSERT_TRUE(r.claims.at(0).ok());
    EXPECT_EQ(r.claims[0].fields->service_date, "20261020");
}

TEST(Edi837, UnitsAndCentsAreConverted) {
    Claim c;
    c.amount = "240.5";
    c.units = "3";
    const auto r = ReadOne(c);
    ASSERT_TRUE(r.claims.at(0).ok());
    EXPECT_EQ(r.claims[0].fields->billed_amount_cents, 24050);
    EXPECT_EQ(r.claims[0].fields->units, 3);
}

TEST(Edi837, SeveralSubscribersAndClaimsKeepTheirOwnPatientAndPayer) {
    std::vector<std::string> body;
    Append(body, Provider());
    Append(body, Subscriber(2, 1, "P-1001", "PAYER-A"));
    Append(body, ClaimSegments(Claim{.id = "CLM-000001"}));
    Append(body, ClaimSegments(Claim{.id = "CLM-000002"}));
    Append(body, Subscriber(3, 1, "P-1003", "PAYER-B"));
    Append(body, ClaimSegments(Claim{.id = "CLM-000003"}));
    const auto r = edi::Read837(File(body));
    ASSERT_FALSE(r.file_error) << r.file_error->detail;
    ASSERT_EQ(r.claims.size(), 3u);
    EXPECT_EQ(r.claims[0].seq, 1);
    EXPECT_EQ(r.claims[2].seq, 3);
    EXPECT_EQ(r.claims[1].fields->patient_id, "P-1001");
    EXPECT_EQ(r.claims[2].fields->patient_id, "P-1003");
    EXPECT_EQ(r.claims[2].fields->payer_code, "PAYER-B");
    EXPECT_LT(r.claims[0].segment, r.claims[1].segment);
}

TEST(Edi837, OtherPayerLoopsInsideAClaimDoNotChangeThePayer) {
    Claim c;
    c.extra = {"SBR*S*18*******MC", "NM1*IL*1*DOE*JOHN****MI*OTHER-ID", "NM1*PR*2*GOVT-B*****PI*GOVT-B"};
    const auto r = ReadOne(c);
    ASSERT_TRUE(r.claims.at(0).ok());
    EXPECT_EQ(r.claims[0].fields->payer_code, "PAYER-A");
    EXPECT_EQ(r.claims[0].fields->patient_id, "P-1001");
}

TEST(Edi837, UnknownSegmentsAreIgnored) {
    std::vector<std::string> body = {"NM1*41*2*DEMO CLINIC*****46*SUBMITTER01", "PER*IC*JANE*TE*5551234"};
    Append(body, Provider());
    body.push_back("N3*1 MAIN ST");
    body.push_back("N4*AUSTIN*TX*78701");
    Append(body, Subscriber());
    body.push_back("DMG*D8*19800101*M");
    Append(body, ClaimSegments(Claim{.extra = {"REF*D9*12345"}}));
    const auto r = edi::Read837(File(body));
    ASSERT_FALSE(r.file_error) << r.file_error->detail;
    ASSERT_TRUE(r.claims.at(0).ok()) << r.claims[0].error_detail;
}

TEST(Edi837, TwoGroupsAndTwoTransactionSetsNumberClaimsAcrossTheFile) {
    const std::string one = File(std::vector<Claim>{Claim{.id = "CLM-000001"}});
    // Second transaction set inside the same group: splice ST..SE of `one` in again with ST02 0002.
    const auto st = one.find("ST*");
    const auto ge = one.find("GE*");
    std::string set2 = one.substr(st, ge - st);
    set2 = Replace(set2, "ST*837*0001", "ST*837*0002");
    set2 = Replace(set2, "*0001~", "*0002~");
    set2 = Replace(set2, "CLM-000001", "CLM-000002");
    std::string text = one.substr(0, ge) + set2 + one.substr(ge);
    text = Replace(text, "GE*1*", "GE*2*");
    const auto r = edi::Read837(text);
    ASSERT_FALSE(r.file_error) << r.file_error->detail;
    ASSERT_EQ(r.claims.size(), 2u);
    EXPECT_EQ(r.claims[1].seq, 2);
    EXPECT_EQ(r.claims[1].fields->claim_id, "CLM-000002");
}

// --- file-level errors: the whole file is rejected ----------------------------------------------

TEST(Edi837FileErrors, F002InterchangeTrailer) {
    EXPECT_EQ(FileCode(File(std::vector<Claim>{Claim{}}, Envelope{.iea02 = "000000002"})), "F002");
    EXPECT_EQ(FileCode(File(std::vector<Claim>{Claim{}}, Envelope{.iea01 = "2"})), "F002");
}

TEST(Edi837FileErrors, F003GroupTrailer) {
    EXPECT_EQ(FileCode(File(std::vector<Claim>{Claim{}}, Envelope{.ge02 = "9"})), "F003");
    EXPECT_EQ(FileCode(File(std::vector<Claim>{Claim{}}, Envelope{.ge01 = "3"})), "F003");
}

TEST(Edi837FileErrors, F004TransactionTrailer) {
    EXPECT_EQ(FileCode(File(std::vector<Claim>{Claim{}}, Envelope{.se02 = "0009"})), "F004");
    EXPECT_EQ(FileCode(File(std::vector<Claim>{Claim{}}, Envelope{.se01 = "99"})), "F004");
    const auto r = edi::Read837(File(std::vector<Claim>{Claim{}}, Envelope{.se01 = "99"}));
    EXPECT_NE(r.file_error->detail.find("99"), std::string::npos) << r.file_error->detail;
    EXPECT_GT(r.file_error->segment, 0);
    EXPECT_TRUE(r.claims.empty()) << "a rejected file has no claims";
}

TEST(Edi837FileErrors, F005NotAn837Professional) {
    EXPECT_EQ(FileCode(File(std::vector<Claim>{Claim{}}, Envelope{.gs08 = "005010X223A2"})), "F005");  // institutional
    EXPECT_EQ(FileCode(File(std::vector<Claim>{Claim{}}, Envelope{.st01 = "835"})), "F005");
    EXPECT_EQ(FileCode(File(std::vector<Claim>{Claim{}}, Envelope{.st03 = "004010X098A1"})), "F005");
}

TEST(Edi837FileErrors, F006BrokenStructure) {
    EXPECT_EQ(FileCode(File(std::vector<Claim>{Claim{}}, Envelope{.with_bht = false})), "F006") << "no BHT";

    std::vector<std::string> misnumbered = {"HL*1**20*1", "NM1*85*2*X*****XX*1234567893", "HL*3*1*22*0"};
    Append(misnumbered, ClaimSegments(Claim{}));
    EXPECT_EQ(FileCode(File(misnumbered)), "F006") << "HL01 skips a number";

    std::vector<std::string> orphan = {"HL*1**20*1", "HL*2*7*22*0"};
    EXPECT_EQ(FileCode(File(orphan)), "F006") << "parent HL does not exist";

    std::vector<std::string> under_provider = Provider();
    Append(under_provider, ClaimSegments(Claim{}));
    EXPECT_EQ(FileCode(File(under_provider)), "F006") << "CLM directly under the billing provider";

    EXPECT_EQ(FileCode(File(ClaimSegments(Claim{}))), "F006") << "CLM before any HL";

    std::vector<std::string> odd_level = {"HL*1**19*1"};
    EXPECT_EQ(FileCode(File(odd_level)), "F006") << "HL level 19";

    const std::string good = File(std::vector<Claim>{Claim{}});
    EXPECT_EQ(FileCode(Replace(good, "SE*", "XX*")), "F006") << "no SE";
    EXPECT_EQ(FileCode(good + "LX*1~"), "F006") << "segment after IEA";
    EXPECT_EQ(FileCode(good.substr(0, good.find("IEA*"))), "F006") << "no IEA";
    EXPECT_EQ(FileCode(Isa() + "~IEA*0*000000001~"), "F006") << "no GS group";
}

TEST(Edi837FileErrors, F007TooManyClaims) {
    const std::string text = File({Claim{.id = "CLM-000001"}, Claim{.id = "CLM-000002"}, Claim{.id = "CLM-000003"}});
    EXPECT_EQ(FileCode(text, 3), "");
    EXPECT_EQ(FileCode(text, 2), "F007");
}

TEST(Edi837FileErrors, TokenizerErrorsPassThrough) {
    EXPECT_EQ(FileCode("hello"), "F001");
    std::string bad = File(std::vector<Claim>{Claim{}});
    bad[150] = '\x7f';
    EXPECT_EQ(FileCode(bad), "F008");
}

// --- claim-level errors: only that claim is left out ---------------------------------------------

TEST(Edi837ClaimErrors, C001MissingSegments) {
    EXPECT_EQ(ClaimCode(Claim{.with_hi = false}), "C001");
    EXPECT_EQ(ClaimCode(Claim{.icd = "BK:4659"}), "C001") << "ICD-9 qualifier is not a principal ICD-10";
    EXPECT_EQ(ClaimCode(Claim{.with_sv1 = false}), "C001");
    EXPECT_EQ(ClaimCode(Claim{.with_date = false}), "C001");

    std::vector<std::string> no_patient = Provider();
    no_patient.push_back("HL*2*1*22*0");
    no_patient.push_back("NM1*PR*2*PAYER*****PI*PAYER-A");
    Append(no_patient, ClaimSegments(Claim{}));
    EXPECT_EQ(edi::Read837(File(no_patient)).claims.at(0).error_code, "C001");

    std::vector<std::string> no_payer = Provider();
    no_payer.push_back("HL*2*1*22*0");
    no_payer.push_back("NM1*IL*1*DOE*JOHN****MI*P-1001");
    Append(no_payer, ClaimSegments(Claim{}));
    EXPECT_EQ(edi::Read837(File(no_payer)).claims.at(0).error_code, "C001");

    std::vector<std::string> no_billing = {"HL*1**20*1"};
    Append(no_billing, Subscriber());
    Append(no_billing, ClaimSegments(Claim{}));
    EXPECT_EQ(edi::Read837(File(no_billing)).claims.at(0).error_code, "C001");
}

TEST(Edi837ClaimErrors, C002ValuesThatDoNotFitTheMessage) {
    EXPECT_EQ(ClaimCode(Claim{.id = ""}), "C002");
    EXPECT_EQ(ClaimCode(Claim{.id = "CLM-0001234567890123456"}), "C002") << "21+ characters";
    EXPECT_EQ(ClaimCode(Claim{.procedure = "HC:992130"}), "C002");
    EXPECT_EQ(ClaimCode(Claim{.icd = "ABK:J0690000"}), "C002") << "9 characters with the dot";

    std::vector<std::string> short_npi = Provider(1, "123456789");
    Append(short_npi, Subscriber());
    Append(short_npi, ClaimSegments(Claim{}));
    EXPECT_EQ(edi::Read837(File(short_npi)).claims.at(0).error_code, "C002");

    std::vector<std::string> long_patient = Provider();
    Append(long_patient, Subscriber(2, 1, "P-10010000000000001"));
    Append(long_patient, ClaimSegments(Claim{}));
    EXPECT_EQ(edi::Read837(File(long_patient)).claims.at(0).error_code, "C002");

    std::vector<std::string> long_payer = Provider();
    Append(long_payer, Subscriber(2, 1, "P-1001", "BLUECROSS1"));
    Append(long_payer, ClaimSegments(Claim{}));
    EXPECT_EQ(edi::Read837(File(long_payer)).claims.at(0).error_code, "C002");
}

TEST(Edi837ClaimErrors, C003BadNumbers) {
    EXPECT_EQ(ClaimCode(Claim{.amount = "15O"}), "C003");
    EXPECT_EQ(ClaimCode(Claim{.amount = "150", .line_amount = "-150"}), "C003");
    EXPECT_EQ(ClaimCode(Claim{.amount = "150.123"}), "C003");
    EXPECT_EQ(ClaimCode(Claim{.units = "0"}), "C003");
    EXPECT_EQ(ClaimCode(Claim{.units = "1.5"}), "C003");
    EXPECT_EQ(ClaimCode(Claim{.units = "65536"}), "C003");
    EXPECT_EQ(ClaimCode(Claim{.units = "65535"}), "");
}

TEST(Edi837ClaimErrors, C004TotalDiffersFromTheLine) {
    const auto r = ReadOne(Claim{.amount = "150", .line_amount = "140"});
    ASSERT_EQ(r.claims.at(0).error_code, "C004");
    EXPECT_NE(r.claims[0].error_detail.find("150"), std::string::npos);
    EXPECT_NE(r.claims[0].error_detail.find("140"), std::string::npos);
    EXPECT_EQ(ClaimCode(Claim{.amount = "150.00", .line_amount = "150"}), "") << "same amount, different spelling";
}

TEST(Edi837ClaimErrors, C005MoreThanOneServiceLine) { EXPECT_EQ(ClaimCode(Claim{.lines = 2}), "C005"); }

TEST(Edi837ClaimErrors, C006NotARealDate) {
    EXPECT_EQ(ClaimCode(Claim{.date = "20260230"}), "C006");
    EXPECT_EQ(ClaimCode(Claim{.date = "2026115"}), "C006");
}

TEST(Edi837ClaimErrors, C007UnsupportedForms) {
    EXPECT_EQ(ClaimCode(Claim{.procedure = "IV:99213"}), "C007");
    EXPECT_EQ(ClaimCode(Claim{.unit_qualifier = "MJ"}), "C007");
    EXPECT_EQ(ClaimCode(Claim{.date = "20261101-20261105", .date_format = "RD8"}), "C007");

    std::vector<std::string> not_npi = Provider(1, "1234567893", "24");
    Append(not_npi, Subscriber());
    Append(not_npi, ClaimSegments(Claim{}));
    EXPECT_EQ(edi::Read837(File(not_npi)).claims.at(0).error_code, "C007");

    std::vector<std::string> dependent = Provider();
    Append(dependent, {"HL*2*1*22*1", "SBR*P********CI", "NM1*IL*1*DOE*JOHN****MI*P-1001",
                       "NM1*PR*2*PAYER*****PI*PAYER-A", "HL*3*2*23*0", "PAT*19", "NM1*QC*1*DOE*JUNIOR"});
    Append(dependent, ClaimSegments(Claim{}));
    const auto r = edi::Read837(File(dependent));
    ASSERT_FALSE(r.file_error) << r.file_error->detail;
    EXPECT_EQ(r.claims.at(0).error_code, "C007");
}

TEST(Edi837ClaimErrors, C008SameClaimTwiceKeepsTheFirst) {
    const auto r = edi::Read837(File({Claim{.id = "CLM-000123"}, Claim{.id = "clm-000123"}, Claim{.id = "CLM-000124"}}));
    ASSERT_EQ(r.claims.size(), 3u);
    EXPECT_TRUE(r.claims[0].ok());
    EXPECT_EQ(r.claims[1].error_code, "C008") << "compared the way Intake stores it (upper case)";
    EXPECT_TRUE(r.claims[2].ok());
}

TEST(Edi837ClaimErrors, C008OnlyCountsClaimsThatWereKept) {
    const auto r = edi::Read837(File({Claim{.id = "CLM-000123", .units = "0"}, Claim{.id = "CLM-000123"}}));
    EXPECT_EQ(r.claims.at(0).error_code, "C003");
    EXPECT_TRUE(r.claims.at(1).ok()) << "the first copy was rejected, so the second is the one kept";
}

TEST(Edi837ClaimErrors, FirstFailingCheckWinsInCodeOrder) {
    // Missing HI (C001) and a bad amount (C003) and two lines (C005): C001 is reported.
    EXPECT_EQ(ClaimCode(Claim{.amount = "x", .lines = 2, .with_hi = false}), "C001");
    EXPECT_EQ(ClaimCode(Claim{.amount = "x", .lines = 2}), "C003");
}

TEST(Edi837ClaimErrors, ABadClaimDoesNotStopTheOthers) {
    const auto r = edi::Read837(
        File({Claim{.id = "CLM-000001"}, Claim{.id = "CLM-000002", .units = "0"}, Claim{.id = "CLM-000003"}}));
    ASSERT_FALSE(r.file_error);
    ASSERT_EQ(r.claims.size(), 3u);
    EXPECT_TRUE(r.claims[0].ok());
    EXPECT_EQ(r.claims[1].error_code, "C003");
    EXPECT_EQ(r.claims[1].claim_id, "CLM-000002");
    EXPECT_TRUE(r.claims[2].ok());
}
