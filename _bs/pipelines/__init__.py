"""Spark-слой учебного ETL-пайплайна.

Модули пакета:

* :mod:`session`  - фабрика SparkSession (подключение, master, конфиги);
* :mod:`schemas`  - явные схемы DataFrame;
* :mod:`sources`  - чтение raw-источников (XML, JSON, YAML);
* :mod:`stage1_xml`, :mod:`stage2_predictions`, :mod:`stage3_metrics` - этапы ETL;
* :mod:`dag`      - построение DAG-диаграммы пайплайна.
"""
