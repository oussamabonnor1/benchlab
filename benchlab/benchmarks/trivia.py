"""General-knowledge trivia, written by hand."""
from __future__ import annotations

import re

from ..core import Benchmark, Item, extract_answer, normalize_text, numbers_equal, parse_number, rng_for, user
from .common import compared, final_text, sample_indices

# (question, accepted answers, topic). Short-answer, unambiguous, well-established facts.
TRIVIA = [
    # geography
    ("What is the capital city of Australia?", ["Canberra"], "geography"),
    ("What is the capital of Canada?", ["Ottawa"], "geography"),
    ("Which river flows through Baghdad?", ["Tigris"], "geography"),
    ("What is the largest ocean on Earth?", ["Pacific"], "geography"),
    ("Which country has the largest land area in the world?", ["Russia", "Russian Federation"], "geography"),
    ("What is the longest river in South America?", ["Amazon"], "geography"),
    ("In which country is the city of Timbuktu?", ["Mali"], "geography"),
    ("What is the capital of New Zealand?", ["Wellington"], "geography"),
    ("Which strait separates Europe from Africa at the western end of the Mediterranean?",
     ["Strait of Gibraltar", "Gibraltar"], "geography"),
    ("What is the highest mountain in Africa?", ["Kilimanjaro", "Mount Kilimanjaro"], "geography"),
    ("Which country is home to the region of Patagonia along with Argentina?", ["Chile"], "geography"),
    ("What is the capital of Turkey?", ["Ankara"], "geography"),
    ("Which desert covers much of northern Africa?", ["Sahara"], "geography"),
    ("What is the smallest country in the world by area?", ["Vatican City", "Vatican", "Holy See"], "geography"),
    ("Which US state is made up of islands in the Pacific and has Honolulu as its capital?", ["Hawaii"], "geography"),
    ("What is the capital of Morocco?", ["Rabat"], "geography"),
    ("Into which sea does the Danube river flow?", ["Black Sea", "Black"], "geography"),
    ("What is the largest island in the Mediterranean Sea?", ["Sicily"], "geography"),
    ("Which country has the most natural lakes, more than half of the world's total?", ["Canada"], "geography"),
    ("What is the capital of Ireland in the Irish language?", ["Baile Átha Cliath", "Baile Atha Cliath"], "geography"),
    # history
    ("In which year did the Berlin Wall fall?", ["1989"], "history"),
    ("Who was the first President of the United States?", ["George Washington", "Washington"], "history"),
    ("In which year did World War I begin?", ["1914"], "history"),
    ("Which ship sank on its maiden voyage in April 1912 after hitting an iceberg?",
     ["Titanic", "RMS Titanic"], "history"),
    ("Who was the first person to walk on the Moon?", ["Neil Armstrong", "Armstrong"], "history"),
    ("In which year did the French Revolution begin with the storming of the Bastille?", ["1789"], "history"),
    ("Which empire was ruled by Genghis Khan?", ["Mongol", "Mongol Empire"], "history"),
    ("In which year did Christopher Columbus first reach the Americas?", ["1492"], "history"),
    ("Who was the British Prime Minister for most of World War II?", ["Winston Churchill", "Churchill"], "history"),
    ("What was the name of the Irish uprising against British rule that began on Easter Monday 1916?",
     ["Easter Rising", "Easter Rebellion"], "history"),
    ("Which ancient wonder was located in Alexandria, Egypt?",
     ["Lighthouse of Alexandria", "Pharos", "Lighthouse"], "history"),
    ("In which year did the Second World War end?", ["1945"], "history"),
    ("Who wrote the 95 Theses in 1517, sparking the Protestant Reformation?", ["Martin Luther", "Luther"], "history"),
    ("Which city was the capital of the Byzantine Empire?", ["Constantinople", "Byzantium", "Istanbul"], "history"),
    ("Who was the first woman to win a Nobel Prize?", ["Marie Curie", "Curie", "Marie Skłodowska-Curie"], "history"),
    ("In which year was the Magna Carta sealed?", ["1215"], "history"),
    ("Which civilisation built Machu Picchu?", ["Inca", "Incas", "Inca Empire"], "history"),
    ("Who was the Soviet leader during the Cuban Missile Crisis?", ["Nikita Khrushchev", "Khrushchev"], "history"),
    ("In which year did the Great Famine in Ireland begin?", ["1845"], "history"),
    ("Who was the first Emperor of Rome?", ["Augustus", "Octavian", "Caesar Augustus"], "history"),
    # science
    ("What is the chemical symbol for gold?", ["Au"], "science"),
    ("What is the most abundant gas in Earth's atmosphere?", ["Nitrogen", "N2"], "science"),
    ("How many bones are in the adult human body?", ["206"], "science"),
    ("What planet is known as the Red Planet?", ["Mars"], "science"),
    ("What is the atomic number of carbon?", ["6"], "science"),
    ("What is the powerhouse of the cell, where most ATP is produced?", ["Mitochondria", "Mitochondrion"], "science"),
    ("Which scientist proposed the theory of general relativity?", ["Albert Einstein", "Einstein"], "science"),
    ("What is the hardest naturally occurring mineral?", ["Diamond"], "science"),
    ("What is the speed of light in a vacuum, in kilometres per second, rounded to the nearest thousand?",
     ["300000", "300,000"], "science"),
    ("Which planet has the most moons confirmed as of 2024?", ["Saturn"], "science"),
    ("What is the chemical formula for table salt?", ["NaCl"], "science"),
    ("What type of blood cells fight infection?",
     ["White blood cells", "White", "Leukocytes", "Leucocytes"], "science"),
    ("What is the boiling point of water at sea level in degrees Fahrenheit?", ["212"], "science"),
    ("Which element has the chemical symbol 'K'?", ["Potassium"], "science"),
    ("What is the largest planet in our solar system?", ["Jupiter"], "science"),
    ("What organ in the human body produces insulin?", ["Pancreas"], "science"),
    ("What is the SI unit of electrical resistance?", ["Ohm", "Ohms"], "science"),
    ("Who is credited with discovering penicillin in 1928?", ["Alexander Fleming", "Fleming"], "science"),
    ("What is the closest star to Earth?", ["Sun", "The Sun"], "science"),
    ("How many chromosomes do humans typically have in each body cell?", ["46"], "science"),
    ("What gas do plants absorb from the air for photosynthesis?", ["Carbon dioxide", "CO2"], "science"),
    ("What is the name of the boundary around a black hole beyond which nothing can escape?",
     ["Event horizon"], "science"),
    # literature & arts
    ("Who wrote 'Pride and Prejudice'?", ["Jane Austen", "Austen"], "arts"),
    ("Who painted the Mona Lisa?", ["Leonardo da Vinci", "Leonardo", "da Vinci"], "arts"),
    ("Who wrote the novel 'Ulysses' published in 1922?", ["James Joyce", "Joyce"], "arts"),
    ("Which playwright wrote 'Waiting for Godot'?", ["Samuel Beckett", "Beckett"], "arts"),
    ("Who composed 'The Four Seasons'?", ["Antonio Vivaldi", "Vivaldi"], "arts"),
    ("In George Orwell's '1984', what is the name of the all-seeing leader?", ["Big Brother"], "arts"),
    ("Who wrote 'One Hundred Years of Solitude'?",
     ["Gabriel García Márquez", "Gabriel Garcia Marquez", "García Márquez", "Garcia Marquez", "Marquez",
      "Márquez"], "arts"),
    ("Which Dutch artist painted 'The Starry Night'?", ["Vincent van Gogh", "van Gogh"], "arts"),
    ("Who wrote the epic poems the 'Iliad' and the 'Odyssey'?", ["Homer"], "arts"),
    ("What is the name of the hobbit who carries the One Ring to Mordor in 'The Lord of the Rings'?",
     ["Frodo", "Frodo Baggins"], "arts"),
    ("Who wrote 'Dracula' (1897)?", ["Bram Stoker", "Stoker"], "arts"),
    ("Which composer wrote the 'Moonlight Sonata'?", ["Ludwig van Beethoven", "Beethoven"], "arts"),
    ("In which city is the Louvre museum?", ["Paris"], "arts"),
    ("Who wrote 'The Picture of Dorian Gray'?", ["Oscar Wilde", "Wilde"], "arts"),
    ("Who sculpted the statue of David in Florence (1501-1504)?", ["Michelangelo"], "arts"),
    ("Which Irish poet wrote 'The Lake Isle of Innisfree'?",
     ["W. B. Yeats", "W.B. Yeats", "William Butler Yeats", "Yeats"], "arts"),
    # sport & games
    ("How many players does a soccer (association football) team have on the field?", ["11", "eleven"], "sport"),
    ("In which city were the 2012 Summer Olympics held?", ["London"], "sport"),
    ("How many squares are on a chessboard?", ["64"], "sport"),
    ("In tennis, what is the term for a score of zero?", ["Love"], "sport"),
    ("Which country won the first FIFA World Cup in 1930?", ["Uruguay"], "sport"),
    ("How many players are on a hurling team on the field?", ["15", "fifteen"], "sport"),
    ("What is the maximum break in snooker (standard, without free balls)?", ["147"], "sport"),
    ("How many rings are on the Olympic flag?", ["5", "five"], "sport"),
    # technology
    ("What does 'HTTP' stand for?", ["Hypertext Transfer Protocol", "HyperText Transfer Protocol"], "tech"),
    ("Who is credited with inventing the World Wide Web?", ["Tim Berners-Lee", "Berners-Lee"], "tech"),
    ("In what year was the first iPhone released?", ["2007"], "tech"),
    ("What programming language was created by Guido van Rossum?", ["Python"], "tech"),
    ("How many bits are in a byte?", ["8", "eight"], "tech"),
    ("What does 'CPU' stand for?", ["Central Processing Unit", "Central Processor Unit"], "tech"),
    ("Which company developed the Windows operating system?", ["Microsoft"], "tech"),
    ("What is the default port number for HTTPS?", ["443"], "tech"),
    ("Who created the Linux kernel?", ["Linus Torvalds", "Torvalds"], "tech"),
    ("What does 'SQL' stand for?", ["Structured Query Language"], "tech"),
    # language & misc
    ("What is the plural of 'cactus' in its traditional Latin form?", ["Cacti"], "language"),
    ("How many days are in a leap year?", ["366"], "misc"),
    ("What is the Roman numeral for 50?", ["L"], "misc"),
    ("What is the currency of Japan?", ["Yen", "Japanese yen"], "misc"),
    ("How many sides does a hexagon have?", ["6", "six"], "misc"),
    ("What is the freezing point of water in degrees Celsius?", ["0", "zero"], "misc"),
    ("Which language has the most native speakers in the world?",
     ["Mandarin", "Mandarin Chinese", "Chinese"], "language"),
    ("What is the official language of Brazil?", ["Portuguese"], "language"),
    ("How many continents are there by the most common (seven-continent) convention?", ["7", "seven"], "misc"),
    ("What is the square root of 169?", ["13"], "misc"),
    ("What colour do you get by mixing blue and yellow paint?", ["Green"], "misc"),
    ("How many minutes are in a full day?", ["1440", "1,440"], "misc"),
    ("Which animal is the national symbol of Scotland?", ["Unicorn"], "misc"),
    ("What is the main ingredient of guacamole?", ["Avocado", "Avocados"], "misc"),
    ("Which planet is closest to the Sun?", ["Mercury"], "science"),
    ("What is the largest mammal on Earth?", ["Blue whale"], "science"),
    ("What is the currency of Switzerland?", ["Swiss franc", "Franc", "CHF"], "misc"),
    ("In which country did the dish paella originate?", ["Spain"], "misc"),
    ("How many strings does a standard guitar have?", ["6", "six"], "misc"),
    ("Which instrument has 88 keys in its standard modern form?", ["Piano"], "misc"),
    ("What is the term for a word that reads the same backwards as forwards, like 'level'?",
     ["Palindrome"], "language"),
    ("How many hearts does an octopus have?", ["3", "three"], "science"),
]


def _alias_match(ans: str, aliases: list[str]) -> bool:
    a = normalize_text(ans)
    for al in aliases:
        n = normalize_text(al)
        if not n:
            continue
        if parse_number(al) is not None and re.fullmatch(r"[\d,\.]+", al.strip()):
            if numbers_equal(parse_number(ans), parse_number(al)):
                return True
            continue
        if re.search(rf"(?<![a-z0-9]){re.escape(n)}(?![a-z0-9])", a):
            return True
    return False


class Trivia(Benchmark):
    key = "trivia"
    name = "General knowledge trivia"
    category = "knowledge"
    description = "Short factual questions, from memory."
    source = "curated"
    reference = "Hand-written; format like TriviaQA / SimpleQA (short, single correct answer)"
    default_max_tokens = 256
    max_items = len(TRIVIA)

    def items(self, n, seed, ctx):
        out = []
        for i in sample_indices(len(TRIVIA), n, rng_for(self.key, seed)):
            q, aliases, topic = TRIVIA[i]
            out.append(Item(id=f"t{i}", messages=user(f"{q}\nReply with a short answer only (a few words), "
                                                      "formatted as: ANSWER: <answer>"),
                            expected=aliases, meta={"topic": topic}, max_tokens=self.default_max_tokens))
        return out

    def grade(self, item, resp, ctx):
        ans = extract_answer(final_text(resp, 300, raw=True))
        return compared(_alias_match(ans, item.expected), item.expected[0], ans)
